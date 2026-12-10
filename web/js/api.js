const API_BASE = "http://127.0.0.1:8000";

function request(path, options = {}) {
  return fetch(API_BASE + path, options).then((res) =>
    res.json().then((data) => ({ ok: res.ok, status: res.status, data }))
  );
}

function getTrips(origin, destination, maxFare) {
  const q = [];
  if (origin) q.push("origin=" + encodeURIComponent(origin));
  if (destination) q.push("destination=" + encodeURIComponent(destination));
  if (maxFare) q.push("max_fare=" + encodeURIComponent(maxFare));
  return request("/trips" + (q.length ? "?" + q.join("&") : ""));
}

function login(email, password) {
  return request("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
}

function bookTrip(tripId, token) {
  return request("/bookings", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + token,
    },
    body: JSON.stringify({ trip_id: tripId, seats: 1 }),
  });
}