(() => {
  const q = (s) => [...document.querySelectorAll(s)];
  const tickSizes = q(".chart-tick-label").map((e) => parseFloat(getComputedStyle(e).fontSize));
  const lines = q("[data-macro-series-chart] svg polyline").map((p) =>
    parseFloat(p.getAttribute("stroke-width")),
  );
  const dots = q("[data-macro-chart-end-dot]").map((d) => {
    const r = d.getBoundingClientRect();
    return { w: r.width, h: r.height, shadow: getComputedStyle(d).boxShadow };
  });
  const charts = q("[data-macro-series-chart]").map((el) => ({
    key: el.getAttribute("data-macro-series-chart"),
    text: el.innerText.replace(/\s+/g, " ").slice(0, 240),
    staleBadge: !!el.querySelector("[class*=border-warning]"),
  }));
  const trend = document.querySelector("[data-commodity-trends]");
  return {
    path: location.pathname,
    innerWidth: window.innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    chartCount: charts.length,
    charts,
    tickMin: tickSizes.length ? Math.min(...tickSizes) : null,
    tickCount: tickSizes.length,
    lineWidths: [...new Set(lines)].sort((a, b) => a - b),
    dots,
    meta: document.querySelector("[data-macro-refresh-meta]")?.innerText.replace(/\s+/g, " "),
    staleBanner: !!document.querySelector("[data-macro-stale-banner]"),
    gridCols: trend ? getComputedStyle(trend).gridTemplateColumns : null,
    theme: document.documentElement.dataset.theme,
    style: document.documentElement.dataset.style,
  };
})()
