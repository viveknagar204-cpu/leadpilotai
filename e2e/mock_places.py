"""Tiny local stand-in for Google Places so the browser test can exercise discovery end to end."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

PLACE = {"id": "e2e-place-1", "displayName": {"text": "E2E Fixture Dental Care"}, "formattedAddress": "1 Fixture Rd, Indore",
         "addressComponents": [{"longText": "Indore", "types": ["locality"]}, {"longText": "Madhya Pradesh", "types": ["administrative_area_level_1"]}],
         "websiteUri": "https://e2e-fixture-dental.invalid-tld-example.com", "internationalPhoneNumber": "+91 98260 33333",
         "businessStatus": "OPERATIONAL", "googleMapsUri": "https://maps.google.com/?cid=e2e", "primaryTypeDisplayName": {"text": "Dental clinic"}}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        ok = self.headers.get("X-Goog-Api-Key") == "AIza-e2e-key-12345"
        self.send_response(200 if ok else 403); self.send_header("content-type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"places": [PLACE]} if ok else {"error": {"message": "bad key"}}).encode())
    def log_message(self, *a): pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 9099), H).serve_forever()
