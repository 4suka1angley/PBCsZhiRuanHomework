"use strict";
const buttons = (query) => Array.from(document.querySelectorAll(query));
const find = (id) => document.getElementById(id);
const items = buttons("#rows > .item");
const choices = buttons("[data-filter]");
const switches = buttons("[data-target]");
const normalize = (value) => value.normalize("NFKC").toLowerCase().trim();
const searchText = items.map((item) => normalize(item.textContent));
let current = "all";
let group = "";
let activeRate = null;

function filterRows() {
  const query = normalize(find("search").value);
  const scene = find("scene").value;
  const visible = items.filter((item, index) =>
    (!scene || item.dataset.scene === scene) && searchText[index].includes(query)
    && (!group || item.dataset.groups.split(" ").includes(group)));
  choices.forEach((button) => {
    const tag = button.dataset.filter;
    button.setAttribute("aria-pressed", String(tag === current));
    button.querySelector("span").textContent = visible.filter((row) =>
      row.dataset.tags.split(" ").includes(tag)).length;
  });
  const selected = new Set(visible.filter((row) => row.dataset.tags.split(" ").includes(current)));
  items.forEach((row) => { row.hidden = !selected.has(row); });
  find("visible").textContent = selected.size + " 题";
  find("empty").hidden = selected.size !== 0;
}
choices.forEach((button) => button.addEventListener("click", () => {
  current = button.dataset.filter;
  filterRows();
}));
find("search").addEventListener("input", filterRows);
function resetScope() {
  group = "";
  activeRate = null;
  find("scope").hidden = true;
  current = "all";
  find("search").value = "";
}
function chooseGroup(key) {
  group = activeRate.dataset[key];
  current = "all";
  find("search").value = "";
  ["top","base"].forEach((id) => find(id).setAttribute("aria-pressed",String(id === key)));
  filterRows();
}
buttons(".rate").forEach((button) => button.addEventListener("click", () => {
  activeRate = button;
  const [a,b] = button.querySelector("small").textContent.split("/");
  find("scene").value = button.dataset.population;
  find("metric").textContent = button.dataset.label + "  " + a + "/" + b;
  find("top").textContent = "分子 " + a + " 题";
  find("base").textContent = "分母 " + b + " 题";
  find("scope").hidden = false;
  chooseGroup(a === "0" ? "base" : "top");
  find("audit").scrollIntoView({block:"start"});
  find(a === "0" ? "base" : "top").focus({preventScroll:true});
}));
["top","base"].forEach((key) => find(key).addEventListener("click", () => chooseGroup(key)));
find("scene").addEventListener("change", () => {
  if (activeRate) resetScope();
  filterRows();
});
function reset() {
  resetScope();
  find("scene").value = "";
  filterRows();
  find("search").focus();
}
find("reset").addEventListener("click", reset);
find("clearScope").addEventListener("click", reset);
switches.forEach((button) => button.addEventListener("click", () => {
  switches.forEach((tab) => {
    tab.setAttribute("aria-pressed", String(button === tab));
    find(tab.dataset.target).hidden = tab !== button;
  });
}));
find("print").addEventListener("click", () => window.print());
filterRows();
function revealCase() {
  const item = items.find((row) => "#" + row.id === location.hash);
  if (!item) return;
  resetScope();
  find("scene").value = "";
  filterRows();
  item.open = true;
  item.scrollIntoView({block:"start"});
}
window.addEventListener("hashchange", revealCase);
revealCase();
