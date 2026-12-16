let accessToken = null;

const notice = document.querySelector("#notice");
const authForm = document.querySelector("#auth-form");
const accountState = document.querySelector("#account-state");
const accountName = document.querySelector("#account-name");
const accountHint = document.querySelector("#account-hint");
const signoutButton = document.querySelector("#signout");
const itemsList = document.querySelector("#items-list");

function showNotice(message, isError = false) {
  notice.textContent = message;
  notice.classList.toggle("is-error", isError);
}

function formatDetail(detail) {
  if (typeof detail === "string") {
    return detail;
  }
  return JSON.stringify(detail);
}

async function apiRequest(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  const response = await fetch(path, { ...options, headers });
  if (response.status === 204) {
    return null;
  }

  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const detail = payload && typeof payload === "object" ? payload.detail : payload;
    throw new Error(detail ? formatDetail(detail) : `Request failed (${response.status})`);
  }
  return payload;
}

function setSignedIn(user) {
  accountState.textContent = user ? "Signed in" : "Signed out";
  accountState.classList.toggle("is-signed-in", Boolean(user));
  accountName.textContent = user ? `Hello, ${user.username}` : "Your workspace is ready";
  accountHint.textContent = user
    ? "Your items are private to your account."
    : "Sign in or create an account to manage items.";
  signoutButton.hidden = !user;
  document.querySelector(".avatar").textContent = user
    ? user.username.charAt(0).toUpperCase()
    : "U";
  if (!user) {
    itemsList.replaceChildren();
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "Sign in to see your items.";
    itemsList.append(empty);
  }
}

async function loadCurrentUser() {
  const user = await apiRequest("/users/me");
  setSignedIn(user);
  await loadItems();
}

async function loadItems() {
  if (!accessToken) {
    return;
  }
  const items = await apiRequest("/items");
  itemsList.replaceChildren();
  if (items.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No items yet. Add one above to get started.";
    itemsList.append(empty);
    return;
  }

  for (const item of items) {
    const card = document.createElement("article");
    card.className = "item-card";
    card.dataset.itemId = item.id;
    card.dataset.description = item.description || "";

    const title = document.createElement("h3");
    title.textContent = item.title;
    const description = document.createElement("p");
    description.textContent = item.description || "No details added.";

    const actions = document.createElement("div");
    actions.className = "item-actions";
    const edit = document.createElement("button");
    edit.className = "button button-secondary";
    edit.type = "button";
    edit.dataset.action = "edit";
    edit.textContent = "Edit";
    const remove = document.createElement("button");
    remove.className = "button button-delete";
    remove.type = "button";
    remove.dataset.action = "delete";
    remove.textContent = "Delete";

    actions.append(edit, remove);
    card.append(title, description, actions);
    itemsList.append(card);
  }
}

authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const action = event.submitter?.value || "login";
  const username = document.querySelector("#username").value.trim();
  const password = document.querySelector("#password").value;

  try {
    if (action === "register") {
      await apiRequest("/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
    }

    const formData = new URLSearchParams({ username, password });
    const token = await apiRequest("/auth/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: formData,
    });
    accessToken = token.access_token;
    await loadCurrentUser();
    showNotice(action === "register" ? "Account created. You are signed in." : "Welcome back.");
  } catch (error) {
    accessToken = null;
    setSignedIn(null);
    showNotice(error.message, true);
  }
});

signoutButton.addEventListener("click", () => {
  accessToken = null;
  setSignedIn(null);
  showNotice("You have signed out.");
});

document.querySelector("#item-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!accessToken) {
    showNotice("Sign in before adding an item.", true);
    return;
  }
  const title = document.querySelector("#item-title");
  const description = document.querySelector("#item-description");
  try {
    await apiRequest("/items", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: title.value.trim(), description: description.value }),
    });
    title.value = "";
    description.value = "";
    await loadItems();
    showNotice("Item added to your list.");
  } catch (error) {
    showNotice(error.message, true);
  }
});

itemsList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button || !accessToken) {
    return;
  }
  const card = button.closest(".item-card");
  const itemId = card.dataset.itemId;

  try {
    if (button.dataset.action === "delete") {
      await apiRequest(`/items/${itemId}`, { method: "DELETE" });
      showNotice("Item deleted.");
    } else {
      const currentTitle = card.querySelector("h3").textContent;
      const currentDescription = card.dataset.description;
      const title = window.prompt("Update the item title:", currentTitle);
      if (title === null) {
        return;
      }
      const description = window.prompt("Update the details:", currentDescription);
      if (description === null) {
        return;
      }
      await apiRequest(`/items/${itemId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: title.trim(), description }),
      });
      showNotice("Item updated.");
    }
    await loadItems();
  } catch (error) {
    showNotice(error.message, true);
  }
});

document.querySelector("#csv-file").addEventListener("change", (event) => {
  const file = event.target.files[0];
  document.querySelector("#file-name").textContent = file
    ? file.name
    : "Choose a CSV file";
});

document.querySelectorAll("[data-csv-action]").forEach((button) => {
  button.addEventListener("click", async () => {
    const file = document.querySelector("#csv-file").files[0];
    if (!file) {
      showNotice("Choose a CSV file first.", true);
      return;
    }

    const formData = new FormData();
    formData.append("file", file);
    const result = document.querySelector("#csv-result");
    result.textContent = "Working...";
    try {
      const data = await apiRequest(`/pandas/${button.dataset.csvAction}`, {
        method: "POST",
        body: formData,
      });
      result.textContent = JSON.stringify(data, null, 2);
      showNotice("CSV analysis complete.");
    } catch (error) {
      result.textContent = "No result yet.";
      showNotice(error.message, true);
    }
  });
});

document.querySelector("#train-model").addEventListener("click", async () => {
  const result = document.querySelector("#ml-result");
  try {
    const features = JSON.parse(document.querySelector("#training-features").value);
    const targets = JSON.parse(document.querySelector("#training-targets").value);
    const data = await apiRequest("/ml/train", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ features, targets }),
    });
    result.textContent = JSON.stringify(data, null, 2);
    showNotice("Model trained. Try a prediction.");
  } catch (error) {
    showNotice(error.message, true);
  }
});

document.querySelector("#predict").addEventListener("click", async () => {
  const result = document.querySelector("#ml-result");
  try {
    const features = JSON.parse(document.querySelector("#prediction-features").value);
    const data = await apiRequest("/ml/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ features }),
    });
    result.textContent = JSON.stringify(data, null, 2);
    showNotice("Prediction ready.");
  } catch (error) {
    showNotice(error.message, true);
  }
});

document.querySelector("#scrape-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = document.querySelector("#scrape-result");
  try {
    const data = await apiRequest("/scrape", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: document.querySelector("#scrape-url").value.trim() }),
    });
    result.textContent = JSON.stringify(data, null, 2);
    showNotice("Page inspected.");
  } catch (error) {
    showNotice(error.message, true);
  }
});

setSignedIn(null);
