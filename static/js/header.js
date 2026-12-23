document.addEventListener('DOMContentLoaded', () => {
    const trim = path => path.replace(/\/$/, '');
    const current = trim(window.location.pathname);

    // The map lives at each portal's root, so only an exact match counts there.
    const links = [...document.querySelectorAll('.app-menu__nav a[href]')];
    const match = links.find((link, index) => {
        const path = trim(link.pathname);
        return current === path || (index > 0 && current.startsWith(path + '/'));
    });
    if (match) {
        match.classList.add('is-active');
        match.setAttribute('aria-current', 'page');
    }

    const button = document.getElementById('userMenuBtn');
    const menu = document.getElementById('userMenu');
    if (!button || !menu) return;

    function setOpen(open) {
        menu.classList.toggle('hidden', !open);
        button.setAttribute('aria-expanded', String(open));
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
