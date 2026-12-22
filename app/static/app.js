// Small screens: open and close the side bar.
const menuButton = document.getElementById("menu-button");
menuButton.addEventListener("click", () => {
  const open = document.getElementById("sidebar").classList.toggle("open");
  menuButton.setAttribute("aria-expanded", open);
});

// The browser "Back" button can show an old copy of a page, with the previous
// current user. Reload it, so that the displayed user is always the real author.
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});

// Lists of lines (parts, measurements...): add an empty line, or remove one.
// Each list ends with a <template> that holds an empty line.
document.addEventListener("click", (event) => {
  const add = event.target.closest("[data-add-line]");
  if (add) {
    const template = document.getElementById(add.dataset.addLine);
    template.before(template.content.cloneNode(true));
    template.previousElementSibling.querySelector("input, select").focus();
  }
  event.target.closest("[data-remove-line]")?.closest(".line").remove();
});
