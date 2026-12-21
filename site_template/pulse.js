export function pulse(growth, rates, formatDate, number) {
  const sentences = [];
  if (Number.isFinite(growth?.pct)) {
    const change = number(Math.abs(growth.pct), 1);
    const movement = change === number(0, 1) ? "was flat" :
      (growth.pct > 0 ? "grew " : "fell ") + change + "%";
    sentences.push(`Real GDP ${movement} in ${growth.d.getUTCFullYear()}.`);
  }
  for (const [name, point] of rates) {
    if (!point) continue;
    let comparison = "";
    if (Number.isFinite(point.chg)) {
      const amount = number(Math.abs(point.chg), 1);
      comparison = amount === number(0, 1) ? ", unchanged from a year earlier" :
        `, ${point.chg > 0 ? "up" : "down"} ${amount} percentage ${amount === number(1, 1) ? "point" : "points"} from a year earlier`;
    }
    sentences.push(`${name} was ${number(point.v, 1)}% in ${formatDate(point.d)}${comparison}.`);
  }
  return sentences.join(" ");
}

export function spark(points, field = "v") {
  const values = points.slice(-12).map(p => p[field]);
  if (values.length < 2 || !values.every(Number.isFinite)) return "";
  const lo = Math.min(...values), range = Math.max(...values) - lo;
  const coords = values.map((v,i) => [2 + i * 116 / (values.length - 1),
    range ? 26 - (v - lo) * 23 / range : 14].join(",")).join(" ");
  return `<svg class="spark" viewBox="0 0 120 29" aria-hidden="true"><polyline points="${coords}" fill="none" stroke="currentColor" stroke-width="2"/></svg>`;
}
