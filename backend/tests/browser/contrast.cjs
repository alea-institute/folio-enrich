// Shared by the color scenarios: the contrast ratio of visible text against what lies behind it.

// Returns [{ text, ratio }] for each visible match, lowest ratio first.
function contrasts(page, selector) {
  return page.locator(selector).evaluateAll(elements => {
    const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    // Paint each layer in order, so any CSS color format and any transparency resolves to a pixel.
    const pixel = colors => {
      canvas.clearRect(0, 0, 1, 1);
      for (const color of colors) { canvas.fillStyle = color; canvas.fillRect(0, 0, 1, 1); }
      return [...canvas.getImageData(0, 0, 1, 1).data].slice(0, 3);
    };
    const luminance = rgb => rgb.map(value => value / 255)
      .map(value => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4))
      .reduce((sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i], 0);
    return elements.filter(element => element.getClientRects().length).map(element => {
      const layers = ['white'];
      const behind = [];
      for (let node = element; node; node = node.parentElement) behind.unshift(getComputedStyle(node).backgroundColor);
      layers.push(...behind);
      const [back, front] = [pixel(layers), pixel([...layers, getComputedStyle(element).color])].map(luminance);
      const ratio = (Math.max(back, front) + 0.05) / (Math.min(back, front) + 0.05);
      return { text: element.textContent.trim().slice(0, 40), ratio: Math.round(ratio * 100) / 100 };
    }).sort((a, b) => a.ratio - b.ratio);
  });
}

module.exports = { contrasts };
