(() => {
  const root = document.documentElement;
  const buttons = [...document.querySelectorAll("[data-theme-toggle]")];
  const navToggle = document.querySelector("[data-nav-toggle]");
  const siteNav = document.querySelector("#app-site-nav");

  function labelFor(theme) {
    return theme === "dark" ? "切换为浅色主题" : "切换为深色主题";
  }

  function sync(theme) {
    root.dataset.theme = theme;
    buttons.forEach((button) => {
      button.setAttribute("aria-label", labelFor(theme));
      button.title = labelFor(theme);
      button.setAttribute("aria-pressed", String(theme === "dark"));
    });
  }

  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      sync(next);
      try {
        localStorage.setItem("qinghe.theme", next);
      } catch (_error) {
        // Theme switching still works when storage is unavailable.
      }
    });
  });

  const closeNav = () => {
    if (!navToggle || !siteNav) return;
    siteNav.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
    navToggle.setAttribute("aria-label", "打开导航");
    document.body.classList.remove("no-scroll");
  };

  if (navToggle && siteNav) {
    navToggle.addEventListener("click", () => {
      const isOpen = siteNav.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(isOpen));
      navToggle.setAttribute("aria-label", isOpen ? "关闭导航" : "打开导航");
      document.body.classList.toggle("no-scroll", isOpen);
    });
    siteNav.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", closeNav);
    });
    window.addEventListener("resize", () => {
      if (window.innerWidth > 1180) closeNav();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closeNav();
        navToggle.focus();
      }
    });
  }

  sync(root.dataset.theme === "dark" ? "dark" : "light");
})();
