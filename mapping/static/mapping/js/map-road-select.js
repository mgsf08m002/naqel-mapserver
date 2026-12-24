/** Open a Riyadh road by tile network id (map click + road name search). */
(function (global) {
    'use strict';

    function uiT(key, fallback) {
        return typeof global.uiT === 'function' ? global.uiT(key, fallback) : fallback;
    }

    function failure(key, fallback) {
        return { success: false, message: uiT(key, fallback) };
    }

    /**
     * Load a road from the server and show it in the side panel.
     * @param {number} roadId - Network id from vector tiles (`id` column).
     * @param {{ enterEditMode?: boolean }} [options] - Pass true to enable map edit mode when opening.
     * @returns {Promise<{success: boolean, road?: object, message?: string}>}
     */
    async function openRiyadhRoadById(roadId, options) {
        var enterEditMode = !!(options && options.enterEditMode);
        var idNum = parseInt(String(roadId), 10);
        if (!idNum) {
            return failure('road_invalid_id', 'Invalid road id.');
        }

        if (typeof global.setRiyadhRoadSelectedId === 'function') {
            global.setRiyadhRoadSelectedId(idNum);
        }
        if (typeof global.applyMapSidePanelOpen === 'function') {
            global.applyMapSidePanelOpen(true);
        }

        try {
            var road = await fetchRoad(idNum);
            if (!road) {
                return failure('road_not_found', 'Road not found.');
            }
            showRoad(road, enterEditMode);
            return { success: true, road: road };
        } catch (err) {
            return failure('road_load_failed', 'Could not load road details.');
        }
    }

    /** The road as it is saved now, or null when it no longer exists. */
    async function fetchRoad(roadId) {
        var resp = await global.apiFetch('/mapping/api/riyadh-road/' + roadId + '/');
        if (resp.status === 404) {
            return null;
        }
        var data = await resp.json();
        if (!resp.ok || !data.success) {
            throw new Error('Road details failed');
        }
        // The shape as saved, shown as "Before" while the road is reshaped.
        data.road.saved_geometry = data.road.geometry;
        return data.road;
    }

    function showRoad(road, enterEditMode) {
        global.selectedRiyadhRoad = road;
        global.approvedLineBeingEdited = road;
        global.lineDrawingHandler.showRiyadhRoadAsLineFeature(road, {
            enterEditMode: enterEditMode,
        });
    }

    function isOnlyViewing() {
        return !global.managerApprovalReviewActive && !global.isMapEditModeActive();
    }

    /** Someone else changed the network: update the open road, unless this user is editing it. */
    async function refreshOpenRiyadhRoad() {
        var open = global.selectedRiyadhRoad;
        if (!open || !isOnlyViewing()) {
            return;
        }
        var road = await fetchRoad(open.riyadh_road_id);
        if (global.selectedRiyadhRoad !== open || !isOnlyViewing()) {
            return;
        }
        if (!road) {
            global.clearMapRoadSelection();
        } else if (
            road.road_version !== open.road_version ||
            road.road_closure !== open.road_closure
        ) {
            var panel = document.getElementById('editSidePanel');
            var collapsed = panel.classList.contains('msp-is-closed');
            showRoad(road, false);
            if (collapsed) {
                global.applyMapSidePanelOpen(false);
            }
        }
        global.dispatchEvent(new CustomEvent('pendingRoadLocks:refresh'));
    }

    global.refreshOpenRiyadhRoad = refreshOpenRiyadhRoad;
    global.openRiyadhRoadById = openRiyadhRoadById;
})(window);
