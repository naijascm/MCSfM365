// Shows the signed-in user's name (email local part, before the @, capitalized)
// and initials in any top-right user area. Reads the user_email cookie.
(function () {
  function getCookie(name) {
    return document.cookie.split("; ").reduce(function (acc, c) {
      var parts = c.split("=");
      return parts[0] === name ? decodeURIComponent(parts.slice(1).join("=")) : acc;
    }, "");
  }

  var email = getCookie("user_email").replace(/^"|"$/g, "");
  if (!email) return;

  var raw = email.split("@")[0];
  var display = raw
    .split(/[._\-]+/)
    .filter(Boolean)
    .map(function (w) { return w.charAt(0).toUpperCase() + w.slice(1); })
    .join(" ");

  var words = display.split(" ").filter(Boolean);
  var initials = words.map(function (w) { return w.charAt(0); }).join("").slice(0, 2).toUpperCase() || "MC";

  document.querySelectorAll("[data-user-name]").forEach(function (el) {
    el.textContent = display;
  });
  document.querySelectorAll("[data-user-initials]").forEach(function (el) {
    el.textContent = initials;
  });
})();
