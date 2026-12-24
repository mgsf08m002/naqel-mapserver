(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', () => {
        const page = document.querySelector('.account-page');
        const editBtn = document.getElementById('editBtn');
        const cancelBtn = document.getElementById('cancelBtn');
        const editableFields = document.querySelectorAll('.editable-field');
        const avatarButton = document.getElementById('profileAvatar');
        const fileInput = document.getElementById('profileInput');
        const imageEl = document.getElementById('profileImage');
        const initialsEl = document.getElementById('profileInitials');
        const removeBtn = document.getElementById('removePhotoBtn');
        const stateEl = document.getElementById('photoState');
        const cropModal = document.getElementById('cropModal');
        const cropImage = document.getElementById('cropImage');
        const closeCropModal = document.getElementById('closeCropModal');
        const cancelCrop = document.getElementById('cancelCrop');
        const saveCrop = document.getElementById('saveCrop');

        if (!page) return;

        const pageI18n = {
            acct_photo_added: page.dataset.i18nPhotoAdded || '',
            acct_photo_none: page.dataset.i18nPhotoNone || '',
            acct_save_crop: page.dataset.i18nSaveCrop || '',
            acct_uploading: page.dataset.i18nUploading || '',
            acct_pick_image: page.dataset.i18nPickImage || '',
        };

        function t(key, fallback) {
            if (pageI18n[key]) return pageI18n[key];
            return typeof window.uiT === 'function' ? window.uiT(key, fallback) : fallback;
        }

        const uploadUrl = page.dataset.uploadUrl || '';
        const removeUrl = page.dataset.removeUrl || '';
        let cropper = null;
        let selectedFile = null;

        const setEditing = (isEditing) => {
            page.classList.toggle('is-editing', isEditing);
            editableFields.forEach((field) => {
                field.disabled = !isEditing;
            });
            if (isEditing) {
                const first = editableFields[0];
                if (first) first.focus();
            }
            syncPasswordTile();
        };

        const cancelEditing = () => {
            editableFields.forEach((field) => {
                field.value = field.dataset.savedValue;
            });
            setEditing(false);
        };

        // A new email needs the current password.
        const emailInput = document.getElementById('email');
        const passwordTile = document.getElementById('currentPasswordTile');
        const passwordInput = document.getElementById('current_password');
        const syncPasswordTile = () => {
            const needed =
                page.classList.contains('is-editing') &&
                emailInput.value.trim().toLowerCase() !== emailInput.dataset.savedValue;
            passwordTile.classList.toggle('is-hidden', !needed);
            passwordInput.disabled = !needed;
        };
        emailInput.addEventListener('input', syncPasswordTile);

        if (page.classList.contains('is-editing')) {
            setEditing(true);
        }

        if (editBtn) {
            editBtn.addEventListener('click', () => setEditing(true));
        }
        if (cancelBtn) {
            cancelBtn.addEventListener('click', cancelEditing);
        }

        if (!avatarButton || !fileInput || !imageEl || !initialsEl) return;

        const syncHeaderAvatars = (imageUrl) => {
            const headerImage = document.getElementById('headerAvatarImage');
            const headerInitials = document.getElementById('headerAvatarInitials');
            const dropdownImage = document.getElementById('dropdownAvatarImage');
            const dropdownInitials = document.getElementById('dropdownAvatarInitials');

            if (imageUrl) {
                if (headerImage) {
                    headerImage.src = imageUrl;
                    headerImage.classList.remove('hidden');
                }
                if (headerInitials) headerInitials.classList.add('hidden');
                if (dropdownImage) {
                    dropdownImage.src = imageUrl;
                    dropdownImage.classList.remove('hidden');
                }
                if (dropdownInitials) dropdownInitials.classList.add('hidden');
            } else {
                if (headerImage) {
                    headerImage.classList.add('hidden');
                    headerImage.removeAttribute('src');
                }
                if (headerInitials) headerInitials.classList.remove('hidden');
                if (dropdownImage) {
                    dropdownImage.classList.add('hidden');
                    dropdownImage.removeAttribute('src');
                }
                if (dropdownInitials) dropdownInitials.classList.remove('hidden');
            }
        };

        const updatePhotoState = (hasPhoto, imageUrl = null) => {
            if (hasPhoto) {
                imageEl.classList.remove('is-hidden');
                if (imageUrl) imageEl.src = imageUrl;
                initialsEl.classList.add('is-hidden');
                if (stateEl) stateEl.textContent = t('acct_photo_added', 'Photo added');
                if (removeBtn) removeBtn.disabled = false;
                syncHeaderAvatars(imageUrl || imageEl.src);
            } else {
                imageEl.classList.add('is-hidden');
                imageEl.removeAttribute('src');
                initialsEl.classList.remove('is-hidden');
                if (stateEl) stateEl.textContent = t('acct_photo_none', 'No photo uploaded');
                if (removeBtn) removeBtn.disabled = true;
                syncHeaderAvatars(null);
            }
        };

        const closeCropModalHandler = () => {
            if (cropper) {
                cropper.destroy();
                cropper = null;
            }
            if (cropModal) cropModal.classList.add('is-hidden');
            if (cropImage) cropImage.src = '';
            fileInput.value = '';
            selectedFile = null;
        };

        const openCropModal = (file) => {
            if (typeof Cropper === 'undefined' || !cropModal || !cropImage) {
                window.notify.tryShow(t('toast_couldnt_load', "Couldn't load"), 'error');
                return;
            }
            selectedFile = file;
            const reader = new FileReader();
            reader.onload = (event) => {
                cropImage.src = event.target.result;
                cropModal.classList.remove('is-hidden');
                if (cropper) cropper.destroy();
                cropper = new Cropper(cropImage, {
                    aspectRatio: 1,
                    viewMode: 1,
                    dragMode: 'move',
                    autoCropArea: 0.8,
                    restore: false,
                    guides: true,
                    center: true,
                    highlight: false,
                    cropBoxMovable: true,
                    cropBoxResizable: true,
                    toggleDragModeOnDblclick: false,
                    minCropBoxWidth: 100,
                    minCropBoxHeight: 100,
                });
            };
            reader.readAsDataURL(file);
        };

        const uploadCroppedImage = () => {
            if (!cropper || !selectedFile) return;
            const canvas = cropper.getCroppedCanvas({
                width: 400,
                height: 400,
                imageSmoothingEnabled: true,
                imageSmoothingQuality: 'high',
            });
            canvas.toBlob((blob) => {
                if (!blob) {
                    window.notify.tryShow(t('toast_couldnt_update_photo', "Couldn't update photo"), 'error');
                    return;
                }
                const formData = new FormData();
                formData.append('profile_image', blob, selectedFile.name);
                if (saveCrop) {
                    saveCrop.disabled = true;
                    saveCrop.textContent = t('acct_uploading', 'Uploading...');
                }
                window.apiFetch(uploadUrl, {
                    method: 'POST',
                    body: formData,
                })
                    .then((response) => response.json())
                    .then((data) => {
                        if (saveCrop) {
                            saveCrop.disabled = false;
                            saveCrop.textContent = t('acct_save_crop', 'Save Crop');
                        }
                        if (data.success) {
                            updatePhotoState(true, data.image_url);
                            closeCropModalHandler();
                            window.notify.tryShow(t('toast_photo_updated', 'Photo updated'), 'success');
                        } else {
                            window.notify.tryShow(
                                data.message || t('toast_couldnt_update_photo', "Couldn't update photo"),
                                'error'
                            );
                        }
                    })
                    .catch(() => {
                        if (saveCrop) {
                            saveCrop.disabled = false;
                            saveCrop.textContent = t('acct_save_crop', 'Save Crop');
                        }
                        window.notify.tryShow(t('toast_couldnt_update_photo', "Couldn't update photo"), 'error');
                    });
            }, 'image/jpeg', 0.95);
        };

        avatarButton.addEventListener('click', () => fileInput.click());

        fileInput.addEventListener('change', () => {
            const file = fileInput.files && fileInput.files[0];
            if (!file) return;
            if (!file.type.startsWith('image/')) {
                window.notify.tryShow(t('acct_pick_image', 'Pick an image file.'), 'error');
                fileInput.value = '';
                return;
            }
            openCropModal(file);
        });

        if (removeBtn) {
            removeBtn.addEventListener('click', () => {
                window.apiFetch(removeUrl, { method: 'POST' })
                    .then((response) => response.json())
                    .then((data) => {
                        if (data.success) {
                            fileInput.value = '';
                            updatePhotoState(false);
                            window.notify.tryShow(t('toast_photo_removed', 'Photo removed'), 'success');
                        } else {
                            window.notify.tryShow(t('toast_couldnt_update_photo', "Couldn't update photo"), 'error');
                        }
                    })
                    .catch(() => {
                        window.notify.tryShow(t('toast_couldnt_update_photo', "Couldn't update photo"), 'error');
                    });
            });
        }

        if (closeCropModal) closeCropModal.addEventListener('click', closeCropModalHandler);
        if (cancelCrop) cancelCrop.addEventListener('click', closeCropModalHandler);
        if (saveCrop) saveCrop.addEventListener('click', uploadCroppedImage);
        if (cropModal) {
            cropModal.addEventListener('click', (event) => {
                if (event.target === cropModal) closeCropModalHandler();
            });
        }
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && cropModal && !cropModal.classList.contains('is-hidden')) {
                closeCropModalHandler();
            }
        });
    });
})();
