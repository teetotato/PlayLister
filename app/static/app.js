"use strict";

const form = document.getElementById("form");
const input = document.getElementById("url-input");
const button = document.getElementById("go-btn");
const statusEl = document.getElementById("status");
const results = document.getElementById("results");

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function setStatus(message, isError) {
  statusEl.textContent = message;
  statusEl.className = isError ? "error" : "";
}

function songLabel(found) {
  return found.artist ? found.artist + " - " + found.title : found.title;
}

function makeLink(text, href, className) {
  const link = el("a", className, text);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

// Links are only rendered for the expected hosts, never for arbitrary URLs from the API.
function addLinks(item, track) {
  const links = el("div", "links");
  if (track.apple_url && track.apple_url.startsWith("https://")) {
    links.append(makeLink("Open in Apple Music", track.apple_url, "link"));
  }
  const youtube = track.found.youtube_url;
  if (youtube && youtube.startsWith("https://www.youtube.com/watch?v=")) {
    links.append(makeLink("Listen on YouTube", youtube, "link secondary"));
  }
  if (links.children.length) item.append(links);
}

// Cover art is only shown from Apple's and Google's image hosts, never from arbitrary URLs.
const COVER_HOSTS = [".mzstatic.com", ".googleusercontent.com"];

function isTrustedImage(url) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && COVER_HOSTS.some((host) => parsed.hostname.endsWith(host));
  } catch (err) {
    return false;
  }
}

function coverPlaceholder() {
  return el("div", "cover placeholder", "\u266a");
}

function renderCover(track) {
  const url = track.artwork_url || track.found.image_url;
  if (!url || !isTrustedImage(url)) return coverPlaceholder();
  const img = el("img", "cover");
  img.alt = "";
  img.loading = "lazy";
  img.referrerPolicy = "no-referrer";
  img.addEventListener("error", () => img.replaceWith(coverPlaceholder()));
  img.src = url;
  return img;
}

function metaLine(album, releaseDate) {
  const year = releaseDate ? releaseDate.slice(0, 4) : "";
  return [album, year].filter(Boolean).join(" \u00b7 ");
}

function formatTimestamp(seconds) {
  if (typeof seconds !== "number" || seconds < 0) return "";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = String(seconds % 60).padStart(2, "0");
  return h ? h + ":" + String(m).padStart(2, "0") + ":" + s : m + ":" + s;
}

function renderTrack(track) {
  const item = el("li");
  const info = el("div", "info");
  item.append(renderCover(track), info);

  if (track.status === "artist_unknown") {
    // The video lists only the song name, so it is shown for reference but not looked up.
    info.append(el("div", "name", track.found.title));
    const when = formatTimestamp(track.found.timestamp_s);
    if (when) info.append(el("div", "meta", "At " + when + " in the video"));
    info.append(el("div", "not-found", "Artist not listed, so no Apple Music link"));
    addLinks(info, track);
    return item;
  }

  if (track.status === "not_found") {
    info.append(el("div", "name", track.found.title));
    if (track.found.artist) info.append(el("div", "artist", track.found.artist));
    if (track.found.album) info.append(el("div", "meta", track.found.album));
    info.append(el("div", "not-found", "Not found on Apple Music"));
    addLinks(info, track);
    return item;
  }

  info.append(el("div", "name", track.track_name || track.found.title));
  info.append(el("div", "artist", track.artist_name || track.found.artist || ""));
  const meta = metaLine(track.album_name, track.release_date);
  if (meta) info.append(el("div", "meta", meta));
  if (track.status === "low_confidence") {
    const badge = el("span", "badge", "Low confidence");
    badge.title = "Original text: " + songLabel(track.found);
    info.append(badge);
  }
  addLinks(info, track);
  return item;
}

function renderResult(data) {
  results.replaceChildren();
  const count = data.tracks.length;
  const header = el("div", "header");
  header.append(el("h2", "", data.video_title));
  const unknown = data.tracks.filter((track) => track.status === "artist_unknown").length;
  let countText = count === 1 ? "1 song" : count + " songs";
  if (unknown) countText += " (" + unknown + " without an artist, so no link)";
  header.append(el("span", "count", countText));
  results.append(header);
  if (count === 0) {
    setStatus("No songs found in this video.", false);
    return;
  }
  setStatus("", false);
  const list = el("ol");
  data.tracks.forEach((track) => list.append(renderTrack(track)));
  results.append(list);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = input.value.trim();
  if (!url) {
    setStatus("Please paste a YouTube video URL.", true);
    return;
  }
  button.disabled = true;
  results.replaceChildren();
  setStatus("Finding songs...", false);
  try {
    const response = await fetch("/api/playlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      setStatus(data.error || "Something went wrong. Please try again.", true);
      return;
    }
    renderResult(data);
  } catch (err) {
    setStatus("Could not reach the PlayLister server.", true);
  } finally {
    button.disabled = false;
  }
});
