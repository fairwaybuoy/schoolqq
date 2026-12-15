(() => {
  // The launcher picks a new port each time. A host cookie survives that change.
  const root = document.documentElement;
  const key = 'schoolqq_background';
  if (document.cookie.split('; ').includes(key + '=lake')) root.classList.add('lake');

  document.addEventListener('DOMContentLoaded', () => {
    const button = document.getElementById('switch-background');
    function updateButton() {
      const lake = root.classList.contains('lake');
      button.title = lake ? '切换至校园插画' : '切换至雪山湖景';
      button.setAttribute('aria-description', button.title);
    }
    button.addEventListener('click', () => {
      const lake = root.classList.toggle('lake');
      updateButton();
      const background = lake ? 'lake' : 'campus';
      document.cookie = key + '=' + background + '; Path=/; Max-Age=31536000; SameSite=Strict';
    });
    updateButton();
  });
})();
