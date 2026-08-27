import fs from 'node:fs';
import path from 'node:path';

const [port, url, widthText, heightText, output, scenario = 'home'] = process.argv.slice(2);
const width = Number(widthText);
const height = Number(heightText);

if (!port || !url || !width || !height || !output) {
  throw new Error('Usage: node cdp_capture.mjs <port> <url> <width> <height> <output>');
}

const target = await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(url)}`, {
  method: 'PUT',
}).then(response => response.json());

const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener('open', resolve, { once: true });
  socket.addEventListener('error', reject, { once: true });
});

let nextId = 0;
const pending = new Map();
const eventWaiters = new Map();
const pageErrors = [];

socket.addEventListener('message', event => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    const { resolve, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(message.error.message));
    else resolve(message.result);
    return;
  }
  if (message.method === 'Runtime.exceptionThrown') {
    pageErrors.push(message.params.exceptionDetails.text);
  }
  const waiters = eventWaiters.get(message.method) || [];
  eventWaiters.delete(message.method);
  waiters.forEach(resolve => resolve(message.params));
});

function command(method, params = {}) {
  const id = ++nextId;
  socket.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

function waitForEvent(method) {
  return new Promise(resolve => {
    const waiters = eventWaiters.get(method) || [];
    waiters.push(resolve);
    eventWaiters.set(method, waiters);
  });
}

await command('Page.enable');
await command('Runtime.enable');
await command('Emulation.setDeviceMetricsOverride', {
  width,
  height,
  deviceScaleFactor: 1,
  mobile: true,
  screenWidth: width,
  screenHeight: height,
});

const loaded = waitForEvent('Page.loadEventFired');
await command('Page.navigate', { url });
await loaded;
await command('Runtime.evaluate', {
  expression: 'new Promise(resolve => setTimeout(resolve, 4000))',
  awaitPromise: true,
});

const scenarioExpressions = {
  sidebar: 'toggleSidebar()',
  city: 'openCityDetail(1)',
  cities: "showTab('cities')",
  photos: "showTab('photos')",
};
if (scenarioExpressions[scenario]) {
  await command('Runtime.evaluate', {
    expression: scenarioExpressions[scenario],
    awaitPromise: true,
  });
  await command('Runtime.evaluate', {
    expression: 'new Promise(resolve => setTimeout(resolve, 1000))',
    awaitPromise: true,
  });
}

const metricsResult = await command('Runtime.evaluate', {
  expression: `JSON.stringify({
    innerWidth, innerHeight,
    bodyScrollWidth: document.body.scrollWidth,
    documentScrollWidth: document.documentElement.scrollWidth,
    mapWidth: document.getElementById('mapContainer')?.getBoundingClientRect().width,
    headerHeight: document.querySelector('.header')?.getBoundingClientRect().height,
    sidebarOpen: document.getElementById('sidebar')?.classList.contains('open'),
    cityDetailVisible: getComputedStyle(document.getElementById('cityDetail')).display !== 'none'
  })`,
  returnByValue: true,
});
const screenshot = await command('Page.captureScreenshot', {
  format: 'png',
  fromSurface: true,
  captureBeyondViewport: false,
});

fs.mkdirSync(path.dirname(output), { recursive: true });
fs.writeFileSync(output, Buffer.from(screenshot.data, 'base64'));
console.log(metricsResult.result.value);
console.log(JSON.stringify({ pageErrors }));

socket.close();
if (pageErrors.length) process.exitCode = 1;
