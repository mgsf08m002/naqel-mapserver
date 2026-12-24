/**
 * Same-origin requests to the app's JSON endpoints.
 *
 * Adds the CSRF header from the cookie at call time, so a tab keeps working after a new
 * sign-in elsewhere. When the session has ended it offers to sign in in a new tab, which
 * keeps unsaved work on this page. Pass `background: true` for polling requests.
 */
(function () {
    'use strict';

    let dialogOpen = false;
    let backgroundNoticeShown = false;

    function csrfToken() {
        const match = document.cookie.match(/(?:^|;\s*)geotrak_csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    async function offerSignIn() {
        if (dialogOpen || !window.notify) return;
        dialogOpen = true;
        const confirmed = await window.notify.confirm({
            title: window.uiT('session_ended_title', 'Session ended'),
            message: window.uiT(
                'session_ended_message',
                'Sign in again in a new tab, then come back here. Unsaved changes stay on this page.'
            ),
            confirmLabel: window.uiT('sign_in', 'Sign in'),
            cancelLabel: window.uiT('cancel', 'Cancel'),
        });
        dialogOpen = false;
        if (confirmed) window.open('/login/', '_blank', 'noopener');
    }

    window.apiFetch = async function (url, options) {
        const { background = false, headers, ...init } = options || {};
        const requestHeaders = new Headers(headers);
        requestHeaders.set('Accept', 'application/json');
        if ((init.method || 'GET').toUpperCase() !== 'GET') {
            requestHeaders.set('X-CSRFToken', csrfToken());
        }

        const response = await fetch(url, {
            credentials: 'same-origin',
            ...init,
            headers: requestHeaders,
        });
        if (response.ok) {
            backgroundNoticeShown = false;
        } else if (response.status === 401) {
            const body = await response.clone().json().catch(() => ({}));
            if (body.code === 'login_required' && !(background && backgroundNoticeShown)) {
                backgroundNoticeShown = true;
                offerSignIn();
            }
        }
        return response;
    };
})();
