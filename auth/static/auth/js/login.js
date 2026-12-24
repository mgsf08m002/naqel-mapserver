/** Sign-in form: one request with email and password. */
document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('loginForm');
    const errorMessage = document.getElementById('errorMessage');
    const submitButton = document.getElementById('loginSubmitBtn');
    const t = window.uiT;

    function showError(message) {
        errorMessage.textContent = message;
        errorMessage.classList.toggle('is-visible', !!message);
    }

    if (new URLSearchParams(window.location.search).get('signed_out') === '1') {
        window.notify.info(t('notice_signed_out', 'Signed out'));
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const email = form.elements.email.value.trim();
        const password = form.elements.password.value;
        if (!email || !password) {
            showError(t('email_password_required', 'Email and password are required'));
            form.elements[email ? 'password' : 'email'].focus();
            return;
        }

        showError('');
        submitButton.disabled = true;
        submitButton.textContent = t('signing_in', 'Signing in...');
        const failed = t('login_failed', 'Sign-in failed. Try again.');
        try {
            const response = await window.apiFetch('/api/login/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email, password, next: form.elements.next.value }),
            });
            const data = await response.json();
            if (data.success) {
                window.location.href = data.redirect_url;
                return;
            }
            showError(data.message || failed);
        } catch (error) {
            showError(failed);
        }
        submitButton.disabled = false;
        submitButton.textContent = t('sign_in', 'Sign in');
    });
});
