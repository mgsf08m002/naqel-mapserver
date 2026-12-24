/** Save and delete roads from the side panel, and tell the user what happened. */
(function() {
    'use strict';

    function uiT(key, fallback) {
        if (typeof window.uiT === 'function') {
            return window.uiT(key, fallback);
        }
        return fallback != null ? fallback : key;
    }

    function toast(message, type) {
        if (message && window.notify && typeof window.notify.tryShow === 'function') {
            window.notify.tryShow(message, type || 'info');
        }
    }

    /** Server request_category → pending-review dialog copy. */
    const PENDING_REVIEW_COPY = {
        delete_road: {
            titleKey: 'review_title_delete',
            titleFallback: 'Delete sent for review',
            bodyKey: 'review_body_delete',
            bodyFallback: 'Waiting for review. The road stays on the map until then.',
        },
        new_road: {
            titleKey: 'review_title_new_road',
            titleFallback: 'New road sent for review',
            bodyKey: 'review_body_new_road',
            bodyFallback: 'Waiting for review. A preview stays on the map until then.',
        },
        new_road_geometry: {
            titleKey: 'review_title_reshape',
            titleFallback: 'Reshape sent for review',
            bodyKey: 'review_body_reshape',
            bodyFallback: 'Waiting for review. It will show on the map once approved.',
        },
        add_road_label: {
            titleKey: 'review_title_add_label',
            titleFallback: 'New label sent for review',
            bodyKey: 'review_body_add_label',
            bodyFallback: 'Waiting for review. It will show on the map once approved.',
        },
        change_road_label: {
            titleKey: 'review_title_change_label',
            titleFallback: 'Label change sent for review',
            bodyKey: 'review_body_change_label',
            bodyFallback: 'Waiting for review. It will show on the map once approved.',
        },
        new_feature_type: {
            titleKey: 'review_title_feature_type',
            titleFallback: 'Road type change sent for review',
            bodyKey: 'review_body_feature_type',
            bodyFallback: 'Waiting for review. It will show on the map once approved.',
        },
        road_attribute_edit: {
            titleKey: 'review_title_attributes',
            titleFallback: 'Update sent for review',
            bodyKey: 'review_body_attributes',
            bodyFallback: 'Waiting for review. It will show on the map once approved.',
        },
    };

    const PENDING_REVIEW_COPY_DEFAULT = {
        titleKey: 'review_title_generic',
        titleFallback: 'Edit sent for review',
        bodyKey: 'review_body_generic',
        bodyFallback: 'Waiting for review. It will show on the map once approved.',
    };

    function pendingReviewCopyForCategory(category) {
        const entry = PENDING_REVIEW_COPY[category] || PENDING_REVIEW_COPY_DEFAULT;
        return {
            title: uiT(entry.titleKey, entry.titleFallback),
            body: uiT(entry.bodyKey, entry.bodyFallback),
        };
    }

    /** @param {number|null} liveClosure - The closure that went live with this save, if any. */
    function openPendingReviewDialog(category, liveClosure) {
        const copy = pendingReviewCopyForCategory(category);

        const existing = document.getElementById('pendingReviewDialog');
        if (existing) {
            existing.remove();
        }

        const backdrop = document.createElement('div');
        backdrop.id = 'pendingReviewDialog';
        backdrop.className = 'msp-review-dialog';
        backdrop.setAttribute('role', 'dialog');
        backdrop.setAttribute('aria-modal', 'true');
        backdrop.setAttribute('aria-labelledby', 'pendingReviewDialogTitle');

        const card = document.createElement('div');
        card.className = 'msp-review-dialog__card';

        const status = document.createElement('p');
        status.className = 'msp-review-dialog__status';
        status.textContent = uiT('review_status', 'Pending review');

        const title = document.createElement('h2');
        title.id = 'pendingReviewDialogTitle';
        title.className = 'msp-review-dialog__title';
        title.textContent = copy.title;

        const message = document.createElement('p');
        message.className = 'msp-review-dialog__body';
        message.textContent = copy.body;

        const doneBtn = document.createElement('button');
        doneBtn.type = 'button';
        doneBtn.className = 'msp-review-dialog__btn';
        doneBtn.textContent = uiT('review_done', 'Done');

        card.appendChild(status);
        card.appendChild(title);
        card.appendChild(message);
        if (liveClosure != null) {
            const closureNote = document.createElement('p');
            closureNote.className = 'msp-review-dialog__body';
            closureNote.textContent =
                liveClosure === 1
                    ? uiT('review_closure_live_closed', 'The road was closed and that is already live.')
                    : uiT('review_closure_live_open', 'The road was reopened and that is already live.');
            card.appendChild(closureNote);
        }
        card.appendChild(doneBtn);
        backdrop.appendChild(card);
        document.body.appendChild(backdrop);

        function onKeyDown(e) {
            if (e.key === 'Escape') {
                e.preventDefault();
                dismiss();
            }
        }

        function dismiss() {
            document.removeEventListener('keydown', onKeyDown);
            backdrop.remove();
        }

        document.addEventListener('keydown', onKeyDown);
        doneBtn.addEventListener('click', dismiss);
        backdrop.addEventListener('click', function (e) {
            if (e.target === backdrop) {
                dismiss();
            }
        });

        try {
            doneBtn.focus();
        } catch (eFocus) {}
    }

    /** The drawn or selected road with everything the user set, or null when there is none. */
    function collectRoadEditData() {
        const handler = window.lineDrawingHandler;
        const road = window.selectedRiyadhRoad || null;
        const geometry = road ? road.geometry : handler.getDrawnLineGeometry();
        if (!geometry) {
            return null;
        }
        const nameEl = document.getElementById('sidebar-feature-name-input');
        const closed = window.getCurrentRoadClosure();
        return {
            geometry: geometry,
            current_feature_label: handler.getCurrentFeatureLabel(),
            fields_data: { name: nameEl ? nameEl.value.trim() : '' },
            road_closure: closed ? 1 : 0,
            closure_changed: closed !== window.initialRoadClosureState,
            is_riyadh_road: !!road,
            riyadh_road_id: road ? window.getSelectedRiyadhRoadId() : null,
            road_version: road ? road.road_version : null,
        };
    }

    /** Rules the server also checks; the user is told at once which one stops the save. */
    function isReadyToSave(editData) {
        const locks = window.PendingRoadLocks;
        if (editData.is_riyadh_road) {
            // Closing or opening stays possible while another edit waits for review.
            return editData.closure_changed || locks.assertRoadEditable(editData.riyadh_road_id);
        }
        if (editData.current_feature_label.toLowerCase() === 'line') {
            toast(uiT('toast_pick_road_type', 'Pick a road type'), 'warning');
            return false;
        }
        return locks.assertNewRoadDrawable(editData.geometry);
    }

    function showSaveOutcome(data, editData) {
        if (data.auto_approved) {
            toast(uiT('toast_changes_live', 'Changes live'), 'success');
        } else if (data.pending_submitted) {
            openPendingReviewDialog(
                data.request_category,
                data.closure_applied ? data.road_closure : null
            );
        } else if (data.closure_applied) {
            toast(
                editData.road_closure === 1
                    ? uiT('toast_closure_saved', 'Closure saved')
                    : uiT('toast_road_reopened', 'Road reopened'),
                'success'
            );
        }
    }

    /** Leave editing after a save. Unsaved previews go; the map shows what is live. */
    function finishEditing() {
        if (window.roadGeometryEdit) {
            window.roadGeometryEdit.stop();
        }
        window.clearDraftLineDrawingFromMap();
        window.setRoadLabelFieldEditing(false);
        window.exitEditModeAfterSuccessfulSave();
    }

    function refreshPendingLocks() {
        window.dispatchEvent(new CustomEvent('pendingRoadLocks:refresh'));
    }

    async function postJson(url, payload) {
        const response = await window.apiFetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        return response.json();
    }

    async function deleteSelectedRoad() {
        const roadId = window.getSelectedRiyadhRoadId();
        if (roadId == null) {
            toast(uiT('toast_select_to_delete', 'Select a road to delete'), 'warning');
            return;
        }
        if (!window.PendingRoadLocks.assertRoadEditable(roadId)) {
            return;
        }
        const data = await postJson('/mapping/api/request/delete/', { road_id: roadId });
        if (!data.success) {
            toast(
                window.safeUserMessage(data, uiT('toast_couldnt_delete', "Couldn't delete. Try again.")),
                'error'
            );
            return;
        }
        finishEditing();
        if (data.auto_approved) {
            window.clearMapRoadSelection();
            window.applyRiyadhNetworkMutationResponse(data);
            toast(uiT('toast_road_deleted', 'Road deleted'), 'success');
        } else {
            openPendingReviewDialog(data.request_category, null);
            window.openRiyadhRoadById(roadId);
        }
        refreshPendingLocks();
    }

    async function saveRoad() {
        const editData = collectRoadEditData();
        if (!editData) {
            toast(uiT('toast_draw_road_first', 'Draw a road first'), 'warning');
            return;
        }
        if (!isReadyToSave(editData)) {
            return;
        }
        const data = await postJson('/mapping/api/save-line-edit/', editData);
        if (!data.success) {
            toast(
                window.safeUserMessage(data, uiT('toast_couldnt_save', "Couldn't save. Try again.")),
                'error'
            );
            if (data.road_changed) {
                // Someone else changed the road: show their version to start over from.
                window.openRiyadhRoadById(editData.riyadh_road_id);
            }
            return;
        }
        if (data.no_changes) {
            toast(uiT('toast_no_changes', 'No changes to save'), 'info');
            return;
        }

        window.runRiyadhRoadSaveMapTransition(function () {
            window.applyRiyadhNetworkMutationResponse(data, editData);
            finishEditing();
        });
        showSaveOutcome(data, editData);
        if (editData.is_riyadh_road || data.auto_approved) {
            // Show the road as it is saved now; a change that waits for review is not live yet.
            window.openRiyadhRoadById(editData.riyadh_road_id || data.remote_road_id);
        } else {
            window.clearMapRoadSelection();
            window.PendingRoadLocks.upsertOptimisticNewRoad(
                editData.geometry,
                data.request_id,
                data.request_category
            );
        }
        if (data.pending_submitted) {
            refreshPendingLocks();
        }
    }

    async function handleSave(saveBtn) {
        const label = saveBtn.querySelector('span');
        const deleting = !!window.__riyadhRoadDeleteIntent;
        // A delete is confirmed for this one try only; if it fails, Save must not repeat it.
        window.clearRiyadhRoadDeleteIntent();
        saveBtn.disabled = true;
        label.textContent = uiT('saving', 'Saving...');
        try {
            await (deleting ? deleteSelectedRoad() : saveRoad());
        } catch (error) {
            toast(
                deleting
                    ? uiT('toast_couldnt_delete', "Couldn't delete. Try again.")
                    : uiT('toast_couldnt_save', "Couldn't save. Try again."),
                'error'
            );
        } finally {
            saveBtn.disabled = false;
            label.textContent = uiT('save', 'Save');
        }
    }

    function initSaveHandler() {
        const saveBtn = document.getElementById('saveBtn');
        if (saveBtn) {
            saveBtn.addEventListener('click', function(event) {
                event.preventDefault();
                handleSave(saveBtn);
            });
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initSaveHandler);
    } else {
        initSaveHandler();
    }
})();
