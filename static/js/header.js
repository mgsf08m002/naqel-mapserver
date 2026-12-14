document.addEventListener('DOMContentLoaded', () => {
    const button = document.getElementById('userMenuBtn');
    const menu = document.getElementById('userMenu');
    const icon = document.getElementById('userMenuIcon');
    if (!button || !menu) return;

    const current = window.location.pathname.replace(/\/$/, '');
    menu.querySelectorAll('a.menu-item[href]').forEach(item => {
        const path = item.pathname.replace(/\/$/, '');
        const active = current === path || current.startsWith(path + '/');
        for (const name of ['active', 'bg-gray-100', 'text-geotrak', 'font-medium']) {
            item.classList.toggle(name, active);
        }
        item.classList.toggle('text-gray-700', !active);
    });

    function setOpen(open) {
        menu.classList.toggle('hidden', !open);
        button.setAttribute('aria-expanded', String(open));
        icon?.classList.toggle('rotate-180', open);
    }

    button.addEventListener('click', () => setOpen(menu.classList.contains('hidden')));
    document.addEventListener('click', event => {
        if (button.contains(event.target) || menu.classList.contains('hidden')) return;
        if (!menu.contains(event.target) || event.target.closest('a')) setOpen(false);
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !menu.classList.contains('hidden')) {
            setOpen(false);
            button.focus();
        }
    });
});
