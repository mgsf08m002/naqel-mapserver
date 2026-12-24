(function () {
    'use strict';

    function t(key, fallback) {
        return typeof window.uiT === 'function' ? window.uiT(key, fallback) : fallback;
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('[data-copy-password]').forEach((button) => {
            button.addEventListener('click', async () => {
                const target = document.querySelector(button.getAttribute('data-copy-password'));
                if (!target) {
                    return;
                }
                const text = target.textContent;
                try {
                    await navigator.clipboard.writeText(text);
                    if (window.notify) {
                        window.notify.success(t('toast_copied', 'Copied'));
                    }
                } catch {
                    if (window.notify) {
                        window.notify.error(t('toast_couldnt_copy', "Couldn't copy"));
                    }
                }
            });
        });

        document.querySelectorAll('[data-dismiss-confirm]').forEach((button) => {
            button.addEventListener('click', (event) => {
                const message = button.getAttribute('data-dismiss-confirm');
                if (message && !window.confirm(message)) {
                    event.preventDefault();
                }
            });
        });

        document.querySelectorAll('.passwords-toggle-reset').forEach((button) => {
            button.addEventListener('click', () => {
                const panel = document.getElementById(button.getAttribute('data-target'));
                if (!panel) {
                    return;
                }
                const willShow = panel.classList.contains('is-hidden');
                document.querySelectorAll('.passwords-reset-panel').forEach((el) => {
                    el.classList.add('is-hidden');
                });
                if (willShow) {
                    panel.classList.remove('is-hidden');
                }
            });
        });
    });
})();
