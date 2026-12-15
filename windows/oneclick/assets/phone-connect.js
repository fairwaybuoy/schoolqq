import {$, api, create} from './browser.js';

const dialog = $('phone-pair');
const canvas = $('phone-qr');
const address = $('phone-network');
const link = $('phone-url');
const refresh = $('renew-phone-code');
const disconnect = $('disconnect-phone');
const status = $('phone-pair-status');

function drawCode(url) {
  const qr = window.qrcode(0, 'M');
  qr.addData(url);
  qr.make();
  const cell = 6;
  const margin = cell * 4;
  canvas.width = canvas.height = qr.getModuleCount() * cell + margin * 2;
  const context = canvas.getContext('2d');
  context.imageSmoothingEnabled = false;
  context.fillStyle = '#fff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.save();
  context.translate(margin, margin);
  qr.renderTo2dContext(context, cell);
  context.restore();
}

async function connect(host) {
  refresh.disabled = disconnect.disabled = address.disabled = true;
  canvas.hidden = link.hidden = true;
  status.textContent = '正在生成连接码…';
  try {
    const result = await api('phone/connect', {address:host || null});
    disconnect.hidden = false;
    address.replaceChildren(...result.addresses.map(value => {
      const option = create('option', value);
      option.value = value;
      return option;
    }));
    address.value = result.address;
    $('phone-network-label').hidden = result.addresses.length < 2;
    drawCode(result.url);
    link.value = result.url;
    canvas.hidden = link.hidden = false;
    status.textContent = '连接码可用 5 分钟，扫码一次即可。';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    refresh.disabled = disconnect.disabled = address.disabled = false;
  }
}

$('connect-phone').addEventListener('click', () => {
  dialog.showModal();
  if (!refresh.disabled) connect();
});
refresh.addEventListener('click', () => connect(address.value));
address.addEventListener('change', () => connect(address.value));
link.addEventListener('click', () => link.select());
disconnect.addEventListener('click', async () => {
  disconnect.disabled = refresh.disabled = address.disabled = true;
  try {
    await api('phone/disconnect', {});
    canvas.hidden = link.hidden = disconnect.hidden = $('phone-network-label').hidden = true;
    link.value = '';
    status.textContent = '手机已断开。';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    disconnect.disabled = refresh.disabled = address.disabled = false;
  }
});
