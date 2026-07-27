// Reads the signed-in user's email from the `user_email` cookie and renders a
// friendly display name, email, and avatar initials into elements that opt in
// with the [data-user-name] / [data-user-email] / [data-user-initials]
// attributes. Shared across pages.
(function () {
  function readCookie(name) {
    var match = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    if (!match) return "";
    // Python may wrap cookie values containing "@" in quotes — strip them.
    return decodeURIComponent(match[1]).replace(/^"|"$/g, "");
  }

  // "ashton.mba@microsoft.com" -> "Ashton Mba"
  function toDisplayName(email) {
    var local = String(email).split("@")[0];
    if (!local) return "";
    return local
      .split(/[._-]+/)
      .filter(Boolean)
      .map(function (part) {
        return part.charAt(0).toUpperCase() + part.slice(1).toLowerCase();
      })
      .join(" ");
  }

  // "Ashton Mba" -> "AM"  (falls back to first two letters if single word)
  function toInitials(name) {
    var words = name.split(" ").filter(Boolean);
    if (words.length === 0) return "";
    if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
    return (words[0].charAt(0) + words[words.length - 1].charAt(0)).toUpperCase();
  }

  function applyUser() {
    var email = readCookie("user_email");
    if (!email) return;
    var name = toDisplayName(email);
    var initials = toInitials(name);
    if (!name) return;

    document.querySelectorAll("[data-user-name]").forEach(function (el) {
      el.textContent = name;
    });
    document.querySelectorAll("[data-user-email]").forEach(function (el) {
      el.textContent = email;
    });
    document.querySelectorAll("[data-user-initials]").forEach(function (el) {
      el.textContent = initials;
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", applyUser);
  } else {
    applyUser();
  }
})();
