(() => {
  const body = document.body;
  const nav = document.querySelector("#landing-nav");
  const navToggle = document.querySelector("[data-nav-toggle]");
  const tabs = [...document.querySelectorAll("[data-public-tab]")];
  const panels = [...document.querySelectorAll("[data-public-panel]")];

  const closeNav = () => {
    if (!nav || !navToggle) return;
    nav.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
    navToggle.setAttribute("aria-label", "打开导航");
    body.classList.remove("no-scroll");
  };

  if (nav && navToggle) {
    navToggle.addEventListener("click", () => {
      const isOpen = nav.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(isOpen));
      navToggle.setAttribute("aria-label", isOpen ? "关闭导航" : "打开导航");
      body.classList.toggle("no-scroll", isOpen);
    });
    nav.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", closeNav);
    });
    window.addEventListener("resize", () => {
      if (window.innerWidth > 1080) closeNav();
    });
  }

  const activateTab = (tab, moveFocus = false) => {
    const key = tab.dataset.publicTab;
    tabs.forEach((item) => {
      const active = item === tab;
      item.setAttribute("aria-selected", String(active));
      item.tabIndex = active ? 0 : -1;
    });
    panels.forEach((panel) => {
      const active = panel.id === `public-panel-${key}`;
      panel.classList.toggle("is-active", active);
      panel.hidden = !active;
    });
    if (moveFocus) tab.focus();
  };

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", (event) => {
      let targetIndex = index;
      if (event.key === "ArrowRight") targetIndex = (index + 1) % tabs.length;
      if (event.key === "ArrowLeft") targetIndex = (index - 1 + tabs.length) % tabs.length;
      if (event.key === "Home") targetIndex = 0;
      if (event.key === "End") targetIndex = tabs.length - 1;
      if (targetIndex !== index) {
        event.preventDefault();
        activateTab(tabs[targetIndex], true);
      }
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeNav();
      navToggle?.focus();
    }
  });
})();
