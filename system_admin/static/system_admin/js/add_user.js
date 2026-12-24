(function() {
    'use strict';

    function t(key, fallback) {
        return typeof window.uiT === 'function' ? window.uiT(key, fallback) : fallback;
    }

    document.addEventListener('DOMContentLoaded', () => {
        const form = document.querySelector('.users-form-card form');
        const userDetailsForm = document.getElementById('userDetailsForm');
        const permissionsForm = document.getElementById('permissionsForm');
        const nextToPermissionsBtn = document.getElementById('nextToPermissionsBtn');
        const backToUserDetailsBtn = document.getElementById('backToUserDetailsBtn');
        const roleSelect = document.getElementById('role');
        const permissionsTitle = document.getElementById('permissionsTitle');
        const permissionsDescription = document.getElementById('permissionsDescription');
        const createUserBtn = document.getElementById('createUserBtn');

        function updatePermissionsUI(role) {
            const isManager = role === 'manager';
            if (permissionsTitle) {
                permissionsTitle.textContent = isManager
                    ? t('add_user_manager_perms_title', 'Manager Permissions')
                    : t('add_user_editor_perms_title', 'Editor Permissions');
            }
            if (permissionsDescription) {
                permissionsDescription.textContent = isManager
                    ? t('add_user_manager_perms_desc', 'Select the permissions you want to grant to this manager.')
                    : t('add_user_editor_perms_desc', 'Select the permissions you want to grant to this editor.');
            }
            if (createUserBtn) {
                createUserBtn.textContent = isManager
                    ? t('add_user_create_manager', 'Create Manager')
                    : t('add_user_create_editor', 'Create Editor');
            }
        }

        nextToPermissionsBtn?.addEventListener('click', (event) => {
            event.preventDefault();
            if (!form?.checkValidity()) {
                form?.reportValidity();
                return;
            }
            const role = roleSelect?.value || '';
            if (role !== 'manager' && role !== 'editor') {
                form.submit();
                return;
            }
            updatePermissionsUI(role);
            userDetailsForm?.classList.add('is-hidden');
            permissionsForm?.classList.remove('is-hidden');
        });

        backToUserDetailsBtn?.addEventListener('click', (event) => {
            event.preventDefault();
            permissionsForm?.classList.add('is-hidden');
            userDetailsForm?.classList.remove('is-hidden');
        });
    });
})();
