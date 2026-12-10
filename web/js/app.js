const msg = document.getElementById("message");
const list = document.getElementById("trip-list");

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function showTrips(items) {
  list.innerHTML = "";
  if (!items.length) {
    list.appendChild(el("p", "No trips found", "empty"));
    return;
  }
  items.forEach((t) => {
    const card = el("article", "", "trip-card");
    const btn = el("button", "Book 1 Seat", "book-btn");
    btn.dataset.tripId = t.id;
    card.append(
      el("h3", `${t.origin} to ${t.destination}`),
      el("p", t.operator),
      el("p", t.bus_type),
      el("p", t.departure_at),
      el("p", `INR ${t.fare_inr}`),
      el("p", `${t.seats_left} seats left`),
      btn
    );
    list.appendChild(card);
  });
}

function search(keepMsg = false) {
  const origin = document.getElementById("origin").value.trim();
  const dest = document.getElementById("destination").value.trim();
  const fare = document.getElementById("max-fare").value.trim();

  if (fare && !/^[1-9]\d*$/.test(fare)) {
    msg.textContent = "Max fare must be a positive whole number";
    return;
  }

  getTrips(origin, dest, fare)
    .then(({ ok, data }) => {
      if (!ok) {
        msg.textContent = data.detail || "Search failed";
        return;
      }
      showTrips(data.items);
      if (!keepMsg) msg.textContent = `${data.total} trips found`;
    })
    .catch(() => {
      msg.textContent = "Could not reach SeatDesk";
    });
}

document.getElementById("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  search();
});

document.getElementById("login-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const email = document.getElementById("email").value.trim();
  const password = document.getElementById("password").value;

  login(email, password)
    .then(({ ok, data }) => {
      if (ok) {
        localStorage.setItem("seatdesk_token", data.access_token);
        msg.textContent = `Logged in as ${email}`;
      } else {
        msg.textContent = data.detail || "Login failed";
      }
    })
    .catch(() => {
      msg.textContent = "Could not reach SeatDesk";
    });
});

list.addEventListener("click", (e) => {
  if (!e.target.classList.contains("book-btn")) return;

  const token = localStorage.getItem("seatdesk_token");
  if (!token) {
    msg.textContent = "Please log in first";
    return;
  }

  bookTrip(Number(e.target.dataset.tripId), token)
    .then(({ status, data }) => {
      if (status === 201) {
        msg.textContent = `Seat held: booking #${data.id}, INR ${data.amount_inr}`;
        search(true);
      } else {
        msg.textContent = data.detail || "Booking failed";
      }
    })
    .catch(() => {
      msg.textContent = "Could not reach SeatDesk";
    });
});

search();