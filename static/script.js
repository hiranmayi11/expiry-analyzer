const itemsTableBody = document.getElementById("itemsTableBody");
const totalItems = document.getElementById("totalItems");
const freshItems = document.getElementById("freshItems");
const expiringItems = document.getElementById("expiringItems");
const wasteLoss = document.getElementById("wasteLoss");
const warningBanner = document.getElementById("warningBanner");
const filterButtons = document.querySelectorAll(".filter-btn");
const addBtn = document.getElementById("addBtn");
const deleteAllBtn = document.getElementById("deleteAllBtn");
const closeModalBtn = document.getElementById("closeModalBtn");
const modalBackdrop = document.getElementById("modalBackdrop");
const itemModal = document.getElementById("itemModal");
const itemForm = document.getElementById("itemForm");

let items = [];
let activeFilter = "All";

async function logout() {
  try {
    const response = await fetch('/api/logout', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      }
    });
    if (response.ok) {
      window.location.href = '/login';
    } else {
      alert('Logout failed');
    }
  } catch (error) {
    alert('An error occurred during logout');
  }
}

async function updateProfileIcon() {
  try {
    const response = await fetch('/api/user-info');
    if (response.ok) {
      const data = await response.json();
      const profileIcon = document.getElementById('profileIcon');
      if (profileIcon && data.username) {
        profileIcon.textContent = data.username.charAt(0).toUpperCase();
      }
    }
  } catch (error) {
    console.log('Could not fetch user info');
  }
}

async function loadItems() {
  try {
    // Try to fetch from backend API first
    const response = await fetch('/api/items');
    if (response.ok) {
      items = await response.json();
      return;
    }
  } catch (error) {
    console.log('Failed to fetch from API, falling back to localStorage');
  }
  
  // Fallback to localStorage
  try {
    const storageKey = "inventoryItems";
    const legacyKey = "expiryAnalyzerItems";
    const stored = localStorage.getItem(storageKey) || localStorage.getItem(legacyKey);
    items = stored ? JSON.parse(stored) : [];
    if (!localStorage.getItem(storageKey) && localStorage.getItem(legacyKey)) {
      localStorage.setItem(storageKey, stored);
    }
  } catch (error) {
    items = [];
  }
}

function refreshItemStatuses() {
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  items.forEach((item) => {
    const expiry = normalizeDate(item.expiryDate || item.expiry_date);
    if (!expiry) {
      item.status = "Unknown";
      item.overdueDays = 0;
      item.days_left = null;
      return;
    }

    const diffMs = expiry.getTime() - today.getTime();
    const diffDays = Math.round(diffMs / 86400000);
    item.days_left = diffDays;
    item.overdueDays = Math.abs(diffDays);

    if (diffDays < 0) {
      item.status = "Expired";
    } else if (diffDays <= 2) {
      item.status = "Expiring";
    } else {
      item.status = "Fresh";
    }
  });
}

function saveItems() {
  localStorage.setItem("inventoryItems", JSON.stringify(items));
}
async function preprocessImage(file) {
    return new Promise((resolve) => {
        const img = new Image();
        const canvas = document.createElement("canvas");
        const ctx = canvas.getContext("2d");

        img.onload = () => {
            if (img.height > img.width) {
                canvas.width = img.height;
                canvas.height = img.width;

                ctx.translate(canvas.width / 2, canvas.height / 2);
                ctx.rotate(Math.PI / 2);
                ctx.drawImage(img, -img.width / 2, -img.height / 2);
            } else {
                canvas.width = img.width;
                canvas.height = img.height;
                ctx.drawImage(img, 0, 0);
            }

            resolve(canvas.toDataURL("image/png"));
        };

        img.src = URL.createObjectURL(file);
    });
}

function showExpiryNotifications() {
  const pending = items.filter(
    (item) => (item.status === "Expired" || item.status === "Expiring") && !item.notifiedExpiry
  );

  if (!pending.length) return;

  const messages = pending.map((item) => {
    if (item.status === "Expired") {
      return `${item.name} has expired.`;
    }
    return `${item.name} is expiring soon.`;
  });

  // Show alert notification
  alert(messages.join(" "));

  // Show browser notification if permission granted
  if ("Notification" in window && Notification.permission === "granted") {
    pending.forEach((item) => {
      if (item.status === "Expiring" && item.days_left >= 0 && item.days_left <= 2) {
        new Notification("Fresh2Finish Alert", {
          body: `The item ${item.name} is expiring soon. Please use it.`,
          icon: "/static/icons/notification-icon.png"
        });
      }
    });
  }

  // Mark items as notified
  pending.forEach((item) => {
    item.notifiedExpiry = true;
  });
  saveItems();
}

// Request browser notification permission
function requestNotificationPermission() {
  if ("Notification" in window && Notification.permission === "default") {
    Notification.requestPermission().then((permission) => {
      if (permission === "granted") {
        console.log("Notification permission granted");
      }
    });
  }
}

function formatStatusLabel(status) {
  if (status === "Fresh") return "Safe";
  if (status === "Expiring") return "Expiring Soon";
  if (status === "Expired") return "Expired";
  if (status === "Unknown") return "No expiry date";
  return String(status);
}
function normalizeDate(value) {
  return value ? new Date(`${value}T00:00:00`) : null;
}

function formatCurrency(amount) {
  return `₹${Number(amount || 0).toFixed(2)}`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDisplayDate(value) {
  if (!value) return "Not set";
  const date = normalizeDate(value);
  if (!date) return value;

  return date.toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric"
  });
}

function getStatus(expiryDate) {
  const expiry = normalizeDate(expiryDate);
  if (!expiry) return "Unknown";

  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const diffMs = expiry.getTime() - today.getTime();
  const diffDays = Math.round(diffMs / 86400000);

  if (diffDays < 0) return "Expired";
  if (diffDays <= 2) return "Expiring";
  return "Fresh";
}

function getFilteredItems() {
  if (activeFilter === "All") return items;
  return items.filter((item) => item.status === activeFilter);
}

function updateSummary() {
  const total = items.length;
  const fresh = items.filter((item) => item.status === "Fresh").length;
  const expiring = items.filter((item) => item.status === "Expiring").length;
  const expiredItems = items.filter((item) => item.status === "Expired");
  const expired = expiredItems.length;
  const waste = expiredItems.reduce((sum, item) => sum + Number(item.price || 0), 0);

  totalItems.textContent = total;
  freshItems.textContent = fresh;
  expiringItems.textContent = expiring;
  wasteLoss.textContent = formatCurrency(waste);

  if (expired > 0) {
    warningBanner.style.display = "flex";
    warningBanner.querySelector("strong").textContent = `${expired} items expired`;
    warningBanner.querySelector("span").textContent = `${formatCurrency(waste)} wasted. Remove expired items to reduce loss.`;
  } else if (expiring > 0) {
    warningBanner.style.display = "flex";
    warningBanner.querySelector("strong").textContent = `${expiring} items expiring soon`;
    warningBanner.querySelector("span").textContent = "Check these items to use them before they spoil.";
  } else {
    warningBanner.style.display = "none";
  }
}

function getOverdueMeta(item) {
  const days_left = item.days_left !== undefined ? item.days_left : item.overdueDays || 0;
  
  if (item.status === "Expired") {
    const days = Math.abs(days_left);
    return {
      label: `${days} day${days === 1 ? "" : "s"} overdue`,
      className: "metric-badge overdue"
    };
  }

  if (item.status === "Expiring") {
    const days = days_left;
    if (days === 0) {
      return {
        label: "Expires today",
        className: "metric-badge today"
      };
    }

    return {
      label: `${days} day${days === 1 ? "" : "s"} left`,
      className: "metric-badge soon"
    };
  }

  if (item.status === "Unknown" || !item.status) {
    return {
      label: "No expiry date",
      className: "metric-badge unknown"
    };
  }

  const days = days_left;
  return {
    label: `${days} day${days === 1 ? "" : "s"} left`,
    className: "metric-badge fresh"
  };
}

function renderItemRow(item) {
  const statusClass =
    item.status === "Fresh"
      ? "status-fresh"
      : item.status === "Expiring"
        ? "status-expiring"
        : item.status === "Expired"
          ? "status-expired"
          : "status-unknown";
  const usedContent = item.used ? "Yes" : `<button class="action-btn mark-used-btn" type="button" data-id="${item._id}">Mark as Used</button>`;
  const overdueMeta = getOverdueMeta(item);
  const safeName = escapeHtml(item.name);
  const safeCategory = escapeHtml(item.category);
  const safeStorage = escapeHtml(item.storage || "General");
  const safeUnit = escapeHtml(item.unit || "");
  const safeStatus = escapeHtml(formatStatusLabel(item.status));
  const actionBtn = `<button class="action-btn delete-btn" type="button" data-id="${item._id}" aria-label="Delete ${safeName}">×</button>`;

  return `
    <tr class="item-row ${item.status ? item.status.toLowerCase() : "unknown"}">
      <td data-label="Name">
        <div class="item-main">
          <div class="item-avatar" aria-hidden="true">${safeName.charAt(0).toUpperCase()}</div>
          <div class="item-copy">
            <strong class="item-name">${safeName}</strong>
            <span class="item-meta">${safeCategory} • ${safeStorage}</span>
          </div>
        </div>
      </td>
      <td data-label="Status"><span class="${statusClass}">${safeStatus}</span></td>
      <td data-label="Used">${usedContent}</td>
      <td data-label="Action">${actionBtn}</td>
      <td data-label="Quantity"><span class="metric-badge quantity">${escapeHtml(item.quantity)} ${safeUnit}</span></td>
      <td data-label="Category"><span class="metric-badge category">${safeCategory}</span></td>
      <td data-label="Expiry Date"><span class="date-text">${formatDisplayDate(item.expiryDate || item.expiry_date)}</span></td>
      <td data-label="Overdue Days"><span class="${overdueMeta.className}">${overdueMeta.label}</span></td>
      <td data-label="Price"><strong class="price-text">${formatCurrency(item.price)}</strong></td>
    </tr>
  `;
}


async function markItemAsUsed(itemId) {
  try {
    const response = await fetch(`/api/items/${itemId}`, {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ used: true })
    });
    
    if (response.ok) {
      await loadItems();
      updateSummary();
      renderItems();
    } else {
      console.error('Failed to mark item as used');
    }
  } catch (error) {
    console.error('Error marking item as used:', error);
  }
}

async function deleteAllItems() {
  if (!confirm("Are you sure you want to delete all items? This action cannot be undone.")) {
    return;
  }

  try {
    const response = await fetch('/api/items/delete-all', {
      method: 'DELETE'
    });
    
    if (response.ok) {
      await loadItems();
      updateSummary();
      renderItems();
    } else {
      console.error('Failed to delete all items');
      alert('Failed to delete all items. Please try again.');
    }
  } catch (error) {
    console.error('Error deleting all items:', error);
    alert('Failed to delete all items. Please try again.');
  }
}

function renderItems() {
  const filteredItems = getFilteredItems();

  if (!filteredItems.length) {
    itemsTableBody.innerHTML = `
      <tr class="empty-row">
        <td colspan="9">
          <div class="empty-state">
            <strong>No items in this view</strong>
            <span>Add a product or switch filters to see tracked inventory here.</span>
          </div>
        </td>
      </tr>
    `;
  } else {
    itemsTableBody.innerHTML = filteredItems.map(renderItemRow).join("");
  }

  itemsTableBody.querySelectorAll(".mark-used-btn").forEach((button) => {
    button.addEventListener("click", (event) => {
      const id = event.currentTarget.dataset.id;
      markItemAsUsed(id);
    });
  });
  
  itemsTableBody.querySelectorAll(".delete-btn").forEach((button) => {
    button.addEventListener("click", (event) => {
      const id = event.currentTarget.dataset.id;
      deleteItem(id);
    });
  });
}

function openModal() {
  modalBackdrop.classList.remove("hidden");
  modalBackdrop.classList.add("active");
  itemModal.classList.add("active");
  document.body.classList.add("modal-open");
}

function closeModal() {
  itemModal.classList.remove("active");
  modalBackdrop.classList.remove("active");
  document.body.classList.remove("modal-open");
  setTimeout(() => {
    modalBackdrop.classList.add("hidden");
  }, 300);
  itemForm.reset();
}

async function handleFormSubmit(event) {
  event.preventDefault();

  const formData = new FormData(itemForm);
  const itemName = formData.get("itemName")?.trim();
  const category = formData.get("category");
  const unit = formData.get("unit");
  const storage = formData.get("storage");
  const purchaseDate = formData.get("purchaseDate");
  const quantity = formData.get("quantity");
  const price = parseFloat(formData.get("price")) || 0;

  if (!itemName || !category || !unit || !storage || !purchaseDate || !quantity) {
    alert("Please fill in all required fields.");
    return;
  }

  try {
    const response = await fetch('/api/items', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        name: itemName,
        category,
        unit,
        storage,
        purchaseDate,
        quantity,
        price
      })
    });

    if (response.ok) {
      await loadItems();
      updateSummary();
      renderItems();
      closeModal();
      
      // Check if item is expiring soon and show notification
      const addedItem = await response.json();
      if (addedItem.status === "Expiring" && addedItem.days_left >= 0 && addedItem.days_left <= 2) {
        alert(`The item ${addedItem.name} is expiring soon. Please use it.`);
      }
    } else {
      const errorData = await response.json();
      alert(errorData.error || "Failed to add item. Please try again.");
    }
  } catch (error) {
    console.error('Error adding item:', error);
    alert("Failed to add item. Please try again.");
  }
}

function setActiveFilter(filter) {
  activeFilter = filter;
  filterButtons.forEach((button) => {
    button.classList.toggle("active", button.dataset.filter === filter);
  });
  renderItems();
}

addBtn.addEventListener("click", openModal);
deleteAllBtn.addEventListener("click", deleteAllItems);
closeModalBtn.addEventListener("click", closeModal);
modalBackdrop.addEventListener("click", (event) => {
  if (event.target === modalBackdrop) closeModal();
});
itemForm.addEventListener("submit", handleFormSubmit);
filterButtons.forEach((button) => {
  button.addEventListener("click", () => setActiveFilter(button.dataset.filter));
});
loadItems().then(() => {
  requestNotificationPermission();
  updateSummary();
  renderItems();
  showExpiryNotifications();
  updateProfileIcon();
});
