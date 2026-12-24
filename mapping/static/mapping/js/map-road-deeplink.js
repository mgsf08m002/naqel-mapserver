/**
 * Open a Riyadh road from ?road=<tile_id> on map load (view-only, no edit mode).
 */
(function (global) {
    'use strict';

    var ROAD_DETAILS_URL = '/mapping/api/riyadh-road/';

    function getRoadIdFromQuery() {
        try {
            return new URLSearchParams(global.location.search).get('road');
        } catch (e) {
            return null;
        }
    }

    async function openRoadFromUrl(roadId) {
        var resp = await window.apiFetch(ROAD_DETAILS_URL + encodeURIComponent(String(roadId)) + '/');
        var data = await resp.json();
        if (!resp.ok || !data || !data.success || !data.road) {
            if (global.notify && typeof global.notify.tryShow === 'function') {
                var fallback =
                    typeof global.uiT === 'function'
                        ? global.uiT('toast_couldnt_open_road', "Couldn't open road")
                        : "Couldn't open road";
                global.notify.tryShow(
                    typeof global.safeUserMessage === 'function'
                        ? global.safeUserMessage(data, fallback)
                        : fallback,
                    'error'
                );
            }
            return;
        }

        if (data.road.geometry && typeof global.geotrakZoomToRoadGeometry === 'function') {
            global.geotrakZoomToRoadGeometry(data.road.geometry);
        }

        if (typeof global.openRiyadhRoadById !== 'function') {
            return;
        }

        await global.openRiyadhRoadById(roadId, { enterEditMode: false });
    }

    // Opening a road also needs the scripts that come after this one.
    document.addEventListener('DOMContentLoaded', function () {
        var roadId = getRoadIdFromQuery();
        if (roadId) {
            global.geotrakMapLoaded.then(function () {
                return openRoadFromUrl(roadId);
            });
        }
    });
})(window);
