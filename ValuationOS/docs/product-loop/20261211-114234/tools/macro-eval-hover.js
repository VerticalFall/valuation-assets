(async () => {
  const surface = document.querySelector('[data-macro-chart-hover-surface="commodity-vix"]');
  let hover = null;
  if (surface) {
    const r = surface.getBoundingClientRect();
    surface.dispatchEvent(
      new PointerEvent("pointermove", {
        bubbles: true,
        clientX: r.left + r.width * 0.66,
        clientY: r.top + r.height * 0.5,
      }),
    );
    await new Promise((res) => setTimeout(res, 500));
    const tip = document.querySelector('[data-macro-chart-tip="commodity-vix"]');
    hover = tip ? tip.innerText.replace(/\s+/g, " ") : null;
    surface.scrollIntoView({ block: "center" });
    await new Promise((res) => setTimeout(res, 200));
  }
  const q = (s) => [...document.querySelectorAll(s)];
  return {
    hover,
    tooltip11: (() => {
      const tip = document.querySelector('[data-macro-chart-tip="commodity-vix"]');
      return tip ? parseFloat(getComputedStyle(tip).fontSize) : null;
    })(),
    tickMin: Math.min(...q(".chart-tick-label").map((e) => parseFloat(getComputedStyle(e).fontSize))),
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    theme: document.documentElement.dataset.theme,
    style: document.documentElement.dataset.style,
  };
})()
