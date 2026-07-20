// Shows the signed-in user's name (email local part, before the @) and
// initials in any top-right user area on the page. Reads the user_email cookie.
(function () {
  function getCookie(name) {
    return document.cookie.split("; ").reduce(function (acc, c) {
      var parts = c.split("=");
      return parts[0] === name ? decodeURIComponent(parts.slice(1).join("=")) : acc;
    }, "");
  }

  var email = getCookie("user_email").replace(/^"|"$/g, "");
  if (!email) return;

  var display = email.split("@")[0];
  var letters = display.match(/[a-z]/gi) || [];
  var initials = (letters.slice(0, 2).join("") || "MC").toUpperCase();

  document.querySelectorAll("[data-user-name]").forEach(function (el) {
    el.textContent = display;
  });
  document.querySelectorAll("[data-user-initials]").forEach(function (el) {
    el.textContent = initials;
  });
})();
