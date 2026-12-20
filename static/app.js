document.addEventListener('DOMContentLoaded', () => {
  if (window.lucide) window.lucide.createIcons({ strokeWidth: 1.8 });

  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('sidebarBackdrop');
  const toggle = document.getElementById('sidebarToggle');
  const shell = document.querySelector('.app-shell');

  toggle?.addEventListener('click', () => {
    if (window.innerWidth <= 860) {
      sidebar?.classList.toggle('open');
      backdrop?.classList.toggle('visible');
    } else {
      shell?.classList.toggle('collapsed');
      localStorage.setItem('erp-sidebar', shell?.classList.contains('collapsed') ? 'collapsed' : 'expanded');
    }
  });

  backdrop?.addEventListener('click', () => {
    sidebar?.classList.remove('open');
    backdrop.classList.remove('visible');
  });

  if (localStorage.getItem('erp-sidebar') === 'collapsed' && window.innerWidth > 860) {
    shell?.classList.add('collapsed');
  }

  document.querySelectorAll('[data-confirm]').forEach((button) => {
    button.addEventListener('click', (event) => {
      if (!window.confirm(button.dataset.confirm)) event.preventDefault();
    });
  });

  document.querySelectorAll('[data-dismiss]').forEach((button) => {
    button.addEventListener('click', () => button.closest('.toast')?.remove());
  });
});