import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Newer Node versions define their own experimental `localStorage` global that shadows jsdom's and has no
// working getItem/setItem. Provide a plain in-memory Storage so the tests behave like a browser.
class MemoryStorage {
  constructor() { this._d = new Map(); }
  get length() { return this._d.size; }
  getItem(k) { return this._d.has(String(k)) ? this._d.get(String(k)) : null; }
  setItem(k, v) { this._d.set(String(k), String(v)); }
  removeItem(k) { this._d.delete(String(k)); }
  clear() { this._d.clear(); }
  key(i) { return [...this._d.keys()][i] ?? null; }
}

if (typeof globalThis.localStorage?.getItem !== "function") {
  globalThis.Storage = MemoryStorage;
  Object.defineProperty(globalThis, "localStorage", { value: new MemoryStorage(), configurable: true, writable: true });
}

// Reduced motion by default so captions appear at once; a test that wants the animation overrides window.matchMedia.
globalThis.window.matchMedia = (query) => ({ matches: query.includes("reduce"), media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });

afterEach(() => {
  cleanup();
  localStorage.clear();
});
