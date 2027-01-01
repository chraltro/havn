// A browser that keeps nothing throws when it is asked to, already at the name `localStorage`.
function get(storage, key, fallback) {
  try {
    return storage().getItem(key);
  } catch {
    return fallback;
  }
}

/** A value of null takes the key away. */
function set(storage, key, value) {
  try {
    if (value === null) storage().removeItem(key);
    else storage().setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

const browser = () => localStorage;
const tab = () => sessionStorage;

export const safeGetItem = (key, fallback = null) => get(browser, key, fallback);
export const safeSetItem = (key, value) => set(browser, key, value);
/** The same for as long as the tab is open. */
export const tabGetItem = (key, fallback = null) => get(tab, key, fallback);
export const tabSetItem = (key, value) => set(tab, key, value);
