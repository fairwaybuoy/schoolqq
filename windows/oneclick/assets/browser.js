export const $ = id => document.getElementById(id);

export function create(tag, text, classes) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (classes) node.className = classes;
  return node;
}

export async function api(path, body) {
  const response = await fetch('/api/' + path, body === undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === 'string' ? data.detail : '服务暂不可用，请稍后重试。');
  }
  return response.json();
}

export function workspaceMessage(text, error = false) {
  const status = $('component-message');
  status.className = 'shell home-message ' + (error ? 'alert' : 'quiet');
  status.textContent = text;
  status.hidden = !text;
}
