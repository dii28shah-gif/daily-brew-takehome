function isValidDateString(str) {
  if (typeof str !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(str)) {
    return false;
  }
  const [y, m, d] = str.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

function getTodayIndiaDate() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

async function loadBanner() {
  const bannerEl = document.getElementById("offer-banner");
  bannerEl.hidden = true;
  try {
    const res = await fetch("banner.json");
    if (!res.ok) return;
    const data = await res.json();
    if (!data || typeof data.text !== "string" || !data.text.trim()) return;
    if (!isValidDateString(data.start_date) || !isValidDateString(data.end_date)) {
      return;
    }
    if (data.start_date > data.end_date) return;

    const todayIst = getTodayIndiaDate();
    if (todayIst >= data.start_date && todayIst <= data.end_date) {
      bannerEl.textContent = data.text;
      bannerEl.hidden = false;
    }
  } catch {
    bannerEl.hidden = true;
  }
}

function showProductError(message) {
  const errEl = document.getElementById("error-box");
  const viewEl = document.getElementById("product-view");
  viewEl.hidden = true;
  errEl.textContent = message;
  errEl.hidden = false;
}

function renderProduct(product) {
  document.title = product.title;
  document.getElementById("product-title").textContent = product.title;
  document.getElementById("product-tagline").textContent = product.tagline;
  document.getElementById("product-price").textContent = "₹" + product.price_inr;
  document.getElementById("product-mrp").textContent = "MRP ₹" + product.mrp_inr;

  const benefitsEl = document.getElementById("benefits-list");
  benefitsEl.replaceChildren();
  for (const item of product.benefits) {
    const li = document.createElement("li");
    li.textContent = item;
    benefitsEl.appendChild(li);
  }

  document.getElementById("ingredients-text").textContent = product.ingredients;
  document.getElementById("serve-text").textContent = product.how_to_serve;

  const faqsEl = document.getElementById("faqs-list");
  faqsEl.replaceChildren();
  for (const faq of product.faqs) {
    const item = document.createElement("div");
    item.className = "sub-item";
    const q = document.createElement("div");
    q.className = "sub-title";
    q.textContent = faq.q;
    const a = document.createElement("p");
    a.textContent = faq.a;
    item.appendChild(q);
    item.appendChild(a);
    faqsEl.appendChild(item);
  }

  document.getElementById("reviews-label").textContent = product.reviews_label;
  const reviewsEl = document.getElementById("reviews-list");
  reviewsEl.replaceChildren();
  for (const rev of product.reviews) {
    const item = document.createElement("div");
    item.className = "sub-item";
    const head = document.createElement("div");
    head.className = "sub-title";
    head.textContent = rev.author + " · " + rev.rating;
    const body = document.createElement("p");
    body.textContent = rev.comment;
    item.appendChild(head);
    item.appendChild(body);
    reviewsEl.appendChild(item);
  }

  document.getElementById("error-box").hidden = true;
  document.getElementById("product-view").hidden = false;
}

async function loadProduct() {
  const params = new URLSearchParams(window.location.search);
  const slug = (params.get("product") || "classic").trim().toLowerCase();

  const classicLink = document.getElementById("nav-classic");
  const hazelnutLink = document.getElementById("nav-hazelnut");
  if (slug === "classic") classicLink.classList.add("active");
  if (slug === "hazelnut") hazelnutLink.classList.add("active");

  if (!/^[a-z0-9_-]+$/.test(slug)) {
    showProductError("Product not found. Try ?product=classic or ?product=hazelnut.");
    return;
  }

  try {
    const res = await fetch("products/" + slug + ".json");
    if (!res.ok) {
      showProductError(
        "Product '" + slug + "' was not found. Use ?product=classic or ?product=hazelnut."
      );
      return;
    }
    const product = await res.json();
    renderProduct(product);
  } catch {
    showProductError("Could not load product data. Please try again.");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  loadBanner();
  loadProduct();
});
