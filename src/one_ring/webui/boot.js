// Runs before first paint so the chosen theme does not flash.
try {
  const theme = localStorage.getItem("or-theme");
  if (/^[a-z-]{1,32}$/.test(theme || "")) document.documentElement.dataset.theme = theme;
} catch { /* storage can be blocked */ }
