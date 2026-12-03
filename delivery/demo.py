#!/usr/bin/env python3
"""Exercise real Gateway routes and save the observed responses and cluster logs."""
import argparse
import collections
import datetime as dt
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent.parent
NAMESPACE = "timepilot"


class Demo:
    def __init__(self, output, base_url):
        self.output = output
        output.mkdir(parents=True, exist_ok=True)
        self.transcript = (output / "transcript.log").open("w")
        self.responses = (output / "responses.jsonl").open("w")
        self.base_url = base_url.rstrip("/")
        self.started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        self.summary = {}
        self.stage = "setup"

    def say(self, message):
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        print(line, flush=True)
        self.transcript.write(line + "\n")
        self.transcript.flush()

    def kube(self, *args, save=None):
        command = ["kubectl", "-n", NAMESPACE, *args]
        self.say("$ " + shlex.join(command))
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=240)
        if result.stdout and not save:
            self.say(result.stdout.rstrip())
        if result.stderr:
            self.say(result.stderr.rstrip())
        if save:
            (self.output / save).write_text(result.stdout)
            self.say(f"Saved {save} ({len(result.stdout.splitlines())} lines)")
            if save.endswith("pods.log"):
                self.say(result.stdout.rstrip())
        result.check_returncode()
        return result.stdout

    def snapshot(self, name):
        self.kube("get", "pods", "-l", "app.kubernetes.io/part-of=delivery-lab", "-o", "wide", save=f"{name}-pods.log")
        self.kube("get", "deployments,replicasets", "-l", "delivery.timepilot/track", "-o", "yaml", save=f"{name}-workloads.yaml")
        self.kube("get", "httproute", "timepilot-delivery", "-o", "yaml", save=f"{name}-route.yaml")

    def request(self, path="/api/v1/version", audience=None, method="GET", body=None, request_id=None):
        request_id = request_id or str(uuid.uuid4())
        headers = {"X-Request-ID": request_id, "Connection": "close"}
        if audience:
            headers["X-Timepilot-Audience"] = audience
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        record = {"time": dt.datetime.now(dt.timezone.utc).isoformat(), "stage": self.stage,
                  "method": method, "path": path, "audience": audience, "request_id": request_id}
        try:
            req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=5) as response:
                raw = response.read().decode()
                payload = json.loads(raw) if raw else None
                # Do not copy users' task contents into the submission artifacts.
                if isinstance(payload, list):
                    payload = {"items_count": len(payload)}
                # Envoy may replace an external X-Request-ID; use the ID seen by the app.
                record["client_request_id"] = request_id
                record["request_id"] = response.headers.get("X-Timepilot-Request-ID", request_id)
                record.update(status=response.status, version=response.headers.get("X-Timepilot-Version"),
                              pod=response.headers.get("X-Timepilot-Pod"), body=payload)
        except urllib.error.HTTPError as error:
            record.update(status=error.code, error=str(error), version=error.headers.get("X-Timepilot-Version"))
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            record.update(status=0, error=str(error))
        self.responses.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.responses.flush()
        return record

    def sample(self, count=20, expected=None, audience=None, delay=0, verbose=False, path="/api/v1/version"):
        counts = collections.Counter()
        pods = set()
        for i in range(count):
            result = self.request(path=path, audience=audience)
            if result["status"] != 200 or not result.get("version"):
                raise RuntimeError(f"Request failed: {result}")
            counts[result["version"]] += 1
            pods.add(result["pod"])
            if verbose or i < 3:
                self.say(f"HTTP {result['status']} version={result['version']} pod={result['pod']}")
            if expected and result["version"] != expected:
                raise RuntimeError(f"Expected {expected}, received {result}")
            if delay:
                time.sleep(delay)
        total = sum(counts.values())
        self.say("Observed distribution: " + ", ".join(f"{v}={n}/{total} ({100*n/total:.1f}%)" for v, n in sorted(counts.items())))
        self.say("Pods serving requests: " + ", ".join(sorted(pods)))
        return dict(counts)

    def converge(self, expected, audience=None):
        # API acceptance and data-plane propagation are separate events.
        end = time.monotonic() + 40
        consecutive = 0
        while time.monotonic() < end:
            result = self.request(audience=audience)
            consecutive = consecutive + 1 if result.get("version") == expected and result["status"] == 200 else 0
            if consecutive >= 8:
                self.say(f"Data plane converged: {expected}")
                return
            time.sleep(.15)
        raise RuntimeError(f"Data plane did not converge to {expected}")

    def route(self, filename):
        self.kube("apply", "-f", f"delivery/routes/{filename}.yaml")
        end = time.monotonic() + 40
        while time.monotonic() < end:
            raw = subprocess.check_output(["kubectl", "-n", NAMESPACE, "get", "httproute", "timepilot-delivery", "-o", "json"], text=True)
            route = json.loads(raw)
            generation = route["metadata"]["generation"]
            for parent in route.get("status", {}).get("parents", []):
                conditions = {c["type"]: c for c in parent.get("conditions", [])}
                if all(conditions.get(key, {}).get("status") == "True" and
                       conditions[key].get("observedGeneration") == generation for key in ("Accepted", "ResolvedRefs")):
                    self.say(f"HTTPRoute Accepted=True ResolvedRefs=True generation={generation}")
                    time.sleep(2)
                    return
            time.sleep(.5)
        raise RuntimeError("HTTPRoute not accepted or backend references unresolved")

    def image(self, version):
        self.kube("set", "image", "deployment/timepilot-release-rolling", f"timepilot=timepilot:release-{version}")

    def rollout(self, track="rolling"):
        self.kube("rollout", "status", f"deployment/timepilot-release-{track}", "--timeout=180s")

    def rolling(self):
        self.stage = "rolling"
        self.say("=== 1. ROLLING: two ready replicas; v1 -> v2 under continuous requests ===")
        self.image("v1")
        self.rollout()
        self.route("rolling")
        self.converge("v1")
        self.sample(expected="v1")
        self.image("v2")
        counts = collections.Counter()
        errors = []
        end = time.monotonic() + 180
        next_snapshot = 0
        while time.monotonic() < end:
            result = self.request()
            counts[result.get("version", "error")] += 1
            self.say(f"HTTP {result['status']} version={result.get('version')} pod={result.get('pod')}")
            if result["status"] != 200:
                errors.append(result)
            if time.monotonic() >= next_snapshot:
                raw = subprocess.check_output(["kubectl", "-n", NAMESPACE, "get", "deployment", "timepilot-release-rolling", "-o", "json"], text=True)
                deployment = json.loads(raw)
                status = deployment.get("status", {})
                self.say("Rolling status: " + json.dumps({k: status.get(k, 0) for k in
                         ("observedGeneration", "replicas", "updatedReplicas", "readyReplicas", "availableReplicas")}))
                next_snapshot = time.monotonic() + 3
                if status.get("observedGeneration", 0) >= deployment["metadata"]["generation"] and status.get("updatedReplicas") == 2 and status.get("availableReplicas") == 2 and status.get("replicas") == 2:
                    break
            time.sleep(.2)
        else:
            raise RuntimeError("Rolling update timed out")
        self.rollout()
        self.converge("v2")
        self.sample(expected="v2")
        if errors or not counts["v1"] or not counts["v2"]:
            raise RuntimeError(f"Rolling verification failed: {counts}, errors={errors}")
        self.summary[self.stage] = {"responses_during_update": dict(counts), "http_errors": len(errors)}
        self.snapshot("01-rolling")

    def active(self, track):
        self.kube("patch", "service", "timepilot-active", "--type=merge", "-p",
                  json.dumps({"spec": {"selector": {"delivery.timepilot/track": track}}}))

    def blue_green(self):
        self.stage = "blue-green"
        self.say("=== 2. BLUE/GREEN: switch active Service selector, then rollback ===")
        self.active("blue")
        self.route("blue-green")
        self.converge("v1")
        results = {"before": self.sample(expected="v1")}
        self.active("green")
        self.converge("v2")
        results["after"] = self.sample(expected="v2")
        self.active("blue")
        self.converge("v1")
        results["rollback"] = self.sample(expected="v1")
        self.summary[self.stage] = results
        self.snapshot("02-blue-green")

    def canary(self):
        self.stage = "canary"
        self.say("=== 3. CANARY: weights 90/10 -> 50/50 -> 0/100 ===")
        results = {}
        for old, new in ((90, 10), (50, 50), (0, 100)):
            self.say(f"Requested weights: v1={old}, v2={new}")
            self.route(f"canary-{old}-{new}")
            if old == 0:
                self.converge("v2")
            counts = self.sample(count=300, expected="v2" if old == 0 else None)
            if old and not (counts.get("v1", 0) and counts.get("v2", 0)):
                raise RuntimeError(f"Both versions must receive traffic: {counts}")
            fraction = counts.get("v2", 0) / 300
            if old == 90 and not .02 <= fraction <= .25:
                raise RuntimeError(f"90/10 distribution is implausible: {counts}")
            if old == 50 and not .30 <= fraction <= .70:
                raise RuntimeError(f"50/50 distribution is implausible: {counts}")
            results[f"{old}/{new}"] = counts
            self.kube("get", "httproute", "timepilot-delivery", "-o", "yaml", save=f"03-canary-{old}-{new}.yaml")
        self.summary[self.stage] = results

    def ab(self):
        self.stage = "ab"
        self.say("=== 4. A/B: X-Timepilot-Audience: beta -> v2; others -> v1 ===")
        self.route("ab")
        self.converge("v1")
        self.converge("v2", audience="beta")
        self.summary[self.stage] = {
            "default": self.sample(expected="v1"),
            "beta": self.sample(expected="v2", audience="beta"),
            "control": self.sample(expected="v1", audience="control"),
        }
        self.say("Shared state check: create via v1, read via v2, delete the demo task")
        created = self.request(path="/api/v1/tasks", method="POST", body={"title": "[delivery-demo] shared state", "status": "todo"})
        if created["status"] != 201:
            raise RuntimeError(f"Create failed: {created}")
        task_id = created["body"]["id"]
        try:
            read = self.request(path=f"/api/v1/tasks/{task_id}", audience="beta")
            if read["status"] != 200 or read.get("version") != "v2" or read["body"]["id"] != task_id:
                raise RuntimeError(f"Shared state check failed: {read}")
            self.say(f"PASS: task {task_id} created by {created['version']} and read by {read['version']}")
        finally:
            deleted = self.request(path=f"/api/v1/tasks/{task_id}", method="DELETE")
            if deleted["status"] != 204:
                raise RuntimeError(f"Demo task cleanup failed for id={task_id}: {deleted}")
        self.snapshot("04-ab")

    def app_logs(self, track):
        command = ["kubectl", "-n", NAMESPACE, "logs", "-l", f"delivery.timepilot/track={track}",
                   "-c", "timepilot", "--tail=-1", f"--since-time={self.started}", "--max-log-requests=10"]
        result = subprocess.run(command, text=True, capture_output=True, check=True, timeout=30)
        (self.output / f"app-{track}.jsonl").write_text(result.stdout)
        records = []
        for line in result.stdout.splitlines():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return records

    def shadow(self):
        self.stage = "shadow"
        self.say("=== 5. SHADOW: client receives v1; the same GET is copied to v2 ===")
        self.route("shadow")
        self.converge("v1")
        ids = set()
        for _ in range(10):
            result = self.request(path="/api/v1/tasks")
            if result["status"] != 200 or result.get("version") != "v1":
                raise RuntimeError(f"Shadow returned a mirror response: {result}")
            ids.add(result["request_id"])
            self.say(f"Client: version=v1 status=200 request_id={result['request_id']}")
        end = time.monotonic() + 20
        while True:
            logs = {track: [r for r in self.app_logs(track) if r.get("http.request.id") in ids] for track in ("blue", "green")}
            if all(ids.issubset({r.get("http.request.id") for r in records if r.get("http.status_code") == 200}) for records in logs.values()):
                break
            if time.monotonic() >= end:
                raise RuntimeError("Not all shadow request IDs reached both backends; inspect app logs")
            time.sleep(1)
        for track, records in logs.items():
            (self.output / f"05-shadow-{track}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n")
            for record in records:
                self.say(f"Backend {track}: " + json.dumps(record, ensure_ascii=False))
        self.summary[self.stage] = {"client_version": "v1", "matched_request_ids": sorted(ids),
                                    "primary_records": len(logs["blue"]), "mirror_records": len(logs["green"])}
        self.snapshot("05-shadow")

    def run(self, strategy):
        if subprocess.check_output(["kubectl", "config", "current-context"], text=True).strip() != "minikube":
            raise RuntimeError("Only the local minikube context is supported")
        steps = {"rolling": self.rolling, "blue-green": self.blue_green, "canary": self.canary, "ab": self.ab, "shadow": self.shadow}
        try:
            self.say(f"TimePilot delivery demo; URL={self.base_url}; artifacts={self.output}")
            for name, step in steps.items():
                if strategy in ("all", name):
                    step()
                    self.summary[name]["passed"] = True
                    self.say(f"PASS: {name}")
                    time.sleep(2)
            self.say("=== ALL REQUESTED STRATEGIES PASSED ===")
        finally:
            for track in ("blue", "green", "rolling"):
                try:
                    self.app_logs(track)
                except Exception as error:
                    self.say(f"Log collection warning: {error}")
            (self.output / "summary.json").write_text(json.dumps(self.summary, ensure_ascii=False, indent=2) + "\n")
            self.responses.close()
            self.transcript.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("strategy", choices=["all", "rolling", "blue-green", "canary", "ab", "shadow"])
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--output", type=Path, default=Path(os.environ.get("DELIVERY_ARTIFACTS", ROOT / "delivery/artifacts" / time.strftime("%Y%m%d-%H%M%S"))))
    args = parser.parse_args()
    Demo(args.output, args.url).run(args.strategy)


if __name__ == "__main__":
    main()
