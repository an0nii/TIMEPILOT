package httpapi

import (
	"encoding/json"
	"io"
	"log/slog"
	"net/http/httptest"
	"testing"

	"timepilot/internal/planner"
)

func TestReleaseIdentity(t *testing.T) {
	handler := New(newFakeStore(), planner.Disabled(), slog.New(slog.NewJSONHandler(io.Discard, nil)), "v2", NewMetrics())
	for _, path := range []string{"/api/v1/version", "/healthz", "/api/v1/tasks", "/missing"} {
		recorder := httptest.NewRecorder()
		request := httptest.NewRequest("GET", path, nil)
		request.Header.Set("X-Request-ID", "gateway-assigned-id")
		handler.ServeHTTP(recorder, request)
		if recorder.Header().Get("X-Timepilot-Request-ID") != "gateway-assigned-id" {
			t.Fatalf("%s: request correlation header missing", path)
		}
		if recorder.Header().Get("X-Timepilot-Version") != "v2" || recorder.Header().Get("X-Timepilot-Pod") == "" {
			t.Fatalf("%s: missing release identity: %v", path, recorder.Header())
		}
		if path == "/api/v1/version" {
			var body map[string]string
			if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
				t.Fatal(err)
			}
			if recorder.Code != 200 || body["version"] != "v2" || body["pod"] != recorder.Header().Get("X-Timepilot-Pod") {
				t.Fatalf("unexpected identity: %s", recorder.Body.String())
			}
		}
	}
}
