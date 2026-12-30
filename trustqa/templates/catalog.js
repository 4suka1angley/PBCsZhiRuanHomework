(() => {
  "use strict";
  const get = id => document.getElementById(id);
  const controls = [get("query"), get("behavior"), get("trap")];
  const groups = [...get("scene").querySelectorAll("button")];
  const normalize = text => text.normalize("NFKC").toLowerCase().replace(/\s/g, "");
  const records = [...get("index").querySelectorAll("a")].map(link => {
    const id = link.hash.slice(1);
    // Keep the fragment distinct from element ids to avoid a native jump under the toolbar.
    const page = get("item-" + id);
    const context = page.querySelector(".context p");
    const text = normalize(link.textContent + " " + (context ? context.textContent : ""));
    return {link, id, page, text};
  });
  let list = records;
  let active = null;
  let section = "all";
  const mobile = () => window.matchMedia("(max-width:700px)").matches;

  function show(record, navigate = false) {
    active = record || null;
    const position = list.indexOf(active);
    for (const r of records) {
      r.page.hidden = r !== active;
      if (r === active) r.link.setAttribute("aria-current", "true");
      else r.link.removeAttribute("aria-current");
    }
    get("empty").hidden = Boolean(active);
    get("position").textContent = (position + 1) + " / " + list.length;
    get("prev").disabled = position <= 0;
    get("next").disabled = position < 0 || position === list.length - 1;
    const compare = get("compare");
    compare.hidden = !active || get("blind").checked;
    if (!active) return;
    compare.hash = active.id;
    const hash = "#" + active.id;
    if (location.hash !== hash) {
      try { history.replaceState(null, "", hash); } catch { /* Some local previews are read-only. */ }
    }
    revealSelection();
    const reader = document.querySelector(".reader");
    reader.scrollTop = 0;
    if (navigate && mobile()) reader.scrollIntoView({block:"start"});
  }

  function revealSelection() {
    if (!active) return;
    const parent = get("index");
    const item = active.link.getBoundingClientRect();
    const viewport = parent.getBoundingClientRect();
    if (item.bottom > viewport.bottom || item.top < viewport.top) {
      parent.scrollTop += item.top - viewport.top - (viewport.height - item.height) / 2;
    }
  }

  function filter(keep = true) {
    const text = normalize(controls[0].value);
    const behavior = controls[1].value;
    const trapsOnly = controls[2].checked;
    groups.forEach(button => button.setAttribute("aria-pressed", String(button.value === section)));
    list = records.filter(r => {
      const data = r.link.dataset;
      r.link.hidden = !(section === "all" || data.section === section)
        || !(behavior === "all" || data.action === behavior)
        || (trapsOnly && data.trap !== "1") || !r.text.includes(text);
      return !r.link.hidden;
    });
    get("count").textContent = "共 " + list.length + " 道题";
    show(keep && list.includes(active) ? active : list[0]);
  }

  function reset() {
    controls[0].value = "";
    controls[1].value = "all";
    controls[2].checked = false;
    section = "all";
    filter(false);
  }

  for (const group of groups) {
    group.addEventListener("click", () => { section = group.value; filter(); });
  }
  for (const r of records) {
    r.link.addEventListener("click", event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      show(r, true);
    });
  }
  controls.forEach(control => control.addEventListener("input", () => filter()));
  get("reset").addEventListener("click", reset);
  get("clear").addEventListener("click", reset);
  window.addEventListener("resize", revealSelection);
  get("prev").addEventListener("click", () => show(list[list.indexOf(active) - 1], true));
  get("next").addEventListener("click", () => show(list[list.indexOf(active) + 1], true));
  function viewMode() {
    const blind = get("blind").checked;
    document.body.classList.toggle("blind", blind);
    if (blind) {
      controls[1].value = "all";
      controls[2].checked = false;
    }
    filter();
  }
  get("blind").addEventListener("change", viewMode);
  get("distribution").addEventListener("click", event => {
    const matrix = get("matrix");
    matrix.hidden = !matrix.hidden;
    event.currentTarget.setAttribute("aria-expanded", String(!matrix.hidden));
  });
  window.addEventListener("hashchange", () => {
    const match = records.find(r => r.link.hash === location.hash);
    if (!match) return;
    if (!list.includes(match)) reset();
    show(match, true);
  });

  document.body.classList.add("enhanced");
  get("matrix").hidden = true;
  active = records.find(r => r.link.hash === location.hash);
  viewMode();
})();
