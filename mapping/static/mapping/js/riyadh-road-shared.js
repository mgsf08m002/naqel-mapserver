/**
 * Shared Riyadh road-network helpers (edit context, network id, road types, label field).
 * Loaded before map-road-select.js and line-drawing.js.
 */
(function (global) {
    'use strict';

    function getRiyadhEditContext() {
        return global.approvedLineBeingEdited || global.selectedRiyadhRoad || null;
    }

    function getRiyadhRoadNetworkId(ctx) {
        if (!ctx) {
            return null;
        }
        return ctx.riyadh_road_id != null ? ctx.riyadh_road_id : ctx.id;
    }

    function isRiyadhSymbologyFclassMapsReady() {
        var inv = global.symbologyCatalog && global.symbologyCatalog.riyadh_label_to_fclass;
        return !!(inv && typeof inv === 'object');
    }

    function resolveRiyadhFclassForFeatureState(featureLabel) {
        var label = String(featureLabel == null ? '' : featureLabel).trim();
        var inv = global.symbologyCatalog && global.symbologyCatalog.riyadh_label_to_fclass;
        return (label && inv && inv[label.toLowerCase()]) || null;
    }

    function fillRoadLabelInputFromFields(fieldsData) {
        var el = document.getElementById('sidebar-feature-name-input');
        if (el) {
            el.value = String((fieldsData && fieldsData.name) || '').trim();
        }
    }

    global.RiyadhRoadShared = {
        getRiyadhEditContext: getRiyadhEditContext,
        getRiyadhRoadNetworkId: getRiyadhRoadNetworkId,
        isRiyadhSymbologyFclassMapsReady: isRiyadhSymbologyFclassMapsReady,
        resolveRiyadhFclassForFeatureState: resolveRiyadhFclassForFeatureState,
        fillRoadLabelInputFromFields: fillRoadLabelInputFromFields,
    };
})(window);
