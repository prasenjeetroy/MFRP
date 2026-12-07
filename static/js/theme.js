// Applies the saved theme before the page paints, to avoid a flash of the wrong colours.
// (A separate file, because the security policy does not allow inline scripts.)
const savedTheme = localStorage.getItem("theme");
if (savedTheme) document.documentElement.dataset.theme = savedTheme;
