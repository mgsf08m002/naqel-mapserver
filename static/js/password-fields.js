/** Show/hide buttons and the "passwords match" hint, for every form that sets a password. */
(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', () => {
        const t = window.uiT;

        document.querySelectorAll('[data-toggle-password]').forEach((button) => {
            const input = document.getElementById(button.dataset.togglePassword);
            const label = button.querySelector('span') || button;
            button.addEventListener('click', () => {
                const reveal = input.type === 'password';
                input.type = reveal ? 'text' : 'password';
                label.textContent = reveal ? t('hide_password', 'Hide') : t('show_password', 'Show');
                if (button.hasAttribute('aria-label')) {
                    button.setAttribute('aria-label', label.textContent);
                }
            });
        });

        const hint = document.getElementById('matchHint');
        const confirm = document.getElementById('confirm_password');
        const password = document.getElementById('new_password') || document.getElementById('password');
        if (!hint || !confirm || !password) return;

        const update = () => {
            const matches = confirm.value === password.value;
            hint.classList.toggle('is-ok', !!confirm.value && matches);
            hint.classList.toggle('is-bad', !!confirm.value && !matches);
            if (!confirm.value) {
                hint.textContent = t('confirm_password_hint', 'Re-enter the password to confirm');
            } else {
                hint.textContent = matches
                    ? t('passwords_match', 'Passwords match')
                    : t('passwords_mismatch', 'Passwords do not match');
            }
        };
        password.addEventListener('input', update);
        confirm.addEventListener('input', update);
    });
})();
