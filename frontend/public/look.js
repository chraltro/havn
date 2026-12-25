// The page's colours before the first paint. The simple view and a shared
// report are light, the engineer view is dark, and which one "/" opens is
// known only when the server has answered. The application takes over from here.
(function () {
  var saved = function (key) {
    try {
      return localStorage.getItem(key);
    } catch (e) {
      return null;
    }
  };
  var path = location.pathname;
  var simple = /^\/simple(\/|$)/.test(path);
  var shared = /^\/r\//.test(path);
  if (path === "/") {
    if (saved("havn_view") === "simple") simple = true;
    // Nobody has been here before: the blank page stays blank until it is known.
    else if (!saved("havn_color_theme")) document.documentElement.style.setProperty("--havn-bg", "Canvas");
  }
  if (shared || (simple && saved("havn_simple_theme") !== "dark")) {
    document.documentElement.style.setProperty("--havn-bg", shared ? "#FFFFFF" : "#F4F6F8");
    document.documentElement.style.setProperty("--havn-text", "#0B0E14");
    document.documentElement.style.colorScheme = "light";
  }
})();
