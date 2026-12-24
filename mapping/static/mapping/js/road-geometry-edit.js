(function() {
    'use strict';

    var vertexMarkers = [];
    var midpointMarkers = [];
    /** All parts of the road being reshaped, as [lng, lat] points. */
    var workingParts = null;
    var roadId = null;
    var mapInstance = null;
    var dblClickHandler = null;
    var doubleClickZoomWasEnabled = false;
    var hintElement = null;
    var visualRafId = null;
    var LEGEND_EXPANDED_KEY = 'roadGeometryEditLegendOpen';

    function readLegendExpandedDefault() {
        try {
            var v = localStorage.getItem(LEGEND_EXPANDED_KEY);
            if (v === '1') {
                return true;
            }
        } catch (e) {}
        return false;
    }

    function persistLegendExpanded(expanded) {
        try {
            localStorage.setItem(LEGEND_EXPANDED_KEY, expanded ? '1' : '0');
        } catch (e) {}
    }

    function uiT(key, fallback) {
        if (typeof window.uiT === 'function') {
            return window.uiT(key, fallback);
        }
        return fallback != null ? fallback : key;
    }

    function escapeHtmlText(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function escapeHtmlAttr(value) {
        return escapeHtmlText(value).replace(/'/g, '&#39;');
    }

    /** Escape a localized tip, then splice in trusted HTML for {token} placeholders. */
    function tipHtml(key, fallback, tokens) {
        var text = escapeHtmlText(uiT(key, fallback));
        if (!tokens) {
            return text;
        }
        Object.keys(tokens).forEach(function (token) {
            text = text.split('{' + token + '}').join(tokens[token]);
        });
        return text;
    }
    var GHOST_SOURCE_ID = 'road-geometry-original-ghost-source';
    var GHOST_LAYER_ID = 'road-geometry-original-ghost-line';

    function getMap() {
        return typeof map !== 'undefined' ? map : null;
    }

    function currentFeatureLabel() {
        var label = 'Line';
        if (window.approvedLineBeingEdited) {
            label = window.approvedLineBeingEdited.current_feature_label || label;
        } else if (window.lineDrawingHandler && typeof window.lineDrawingHandler.getCurrentFeatureLabel === 'function') {
            label = window.lineDrawingHandler.getCurrentFeatureLabel();
        }
        return label;
    }

    function paintNewLegendSwatch() {
        var host = document.getElementById('road-geometry-new-legend-swatch');
        if (!host) {
            return;
        }

        var label = currentFeatureLabel() || 'Line';

        var closed = false;
        try {
            if (typeof window.getCurrentRoadClosure === 'function') {
                closed = !!window.getCurrentRoadClosure();
            }
        } catch (e0) {}

        var closureKey = (window.RoadClosure && window.RoadClosure.FEATURE_LABEL) || 'Road Closure';
        var style = null;
        if (typeof window.getVisualizationStyle === 'function') {
            style = closed
                ? window.getVisualizationStyle(closureKey) || window.getVisualizationStyle(label)
                : window.getVisualizationStyle(label);
        }

        while (host.firstChild) {
            host.removeChild(host.firstChild);
        }

        if (!style) {
            var fb = document.createElement('span');
            fb.className = 'rge-legend__line rge-legend__line--fallback';
            host.appendChild(fb);
            return;
        }

        var color = style.lineColor || '#0f2d53';
        var w = Number(style.lineWidth) || 4;
        var wSvg = Math.max(2, Math.min(7, w * 0.38));

        var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'rge-legend__swatch-svg');
        svg.setAttribute('viewBox', '0 0 72 12');
        svg.setAttribute('preserveAspectRatio', 'none');
        svg.setAttribute('aria-hidden', 'true');

        var line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        line.setAttribute('x1', '2');
        line.setAttribute('y1', '6');
        line.setAttribute('x2', '70');
        line.setAttribute('y2', '6');
        line.setAttribute('stroke', color);
        line.setAttribute('stroke-width', String(wSvg));
        line.setAttribute('stroke-linecap', 'round');
        line.setAttribute('fill', 'none');

        var dash = style.lineDasharray;
        if (dash && Array.isArray(dash) && dash.length >= 2) {
            var a = Number(dash[0]);
            var b = Number(dash[1]);
            if (isFinite(a) && isFinite(b) && a > 0) {
                line.setAttribute('stroke-dasharray', a * 0.35 + ' ' + b * 0.35);
            }
        }

        svg.appendChild(line);
        host.appendChild(svg);
    }

    function workingGeometry() {
        return window.GeometryNormalize.fromParts(workingParts);
    }

    /** Call fn(part, index) for each stretch between two points, in marker order. */
    function forEachSegment(fn) {
        workingParts.forEach(function(part) {
            for (var i = 0; i < part.length - 1; i++) {
                fn(part, i);
            }
        });
    }

    function segmentMidpoint(part, index) {
        var a = part[index];
        var b = part[index + 1];
        return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    }

    function pushMapVisualizationOnly() {
        var geometry = workingGeometry();
        if (!geometry) {
            return;
        }
        if (typeof window.setSelectedOverlayGeometry === 'function') {
            window.setSelectedOverlayGeometry(geometry);
        }
        if (roadId != null && window.lineDrawingHandler) {
            window.lineDrawingHandler.updateRiyadhRoadVisualization(roadId, currentFeatureLabel(), geometry);
        }
        var marker = 0;
        forEachSegment(function(part, index) {
            if (midpointMarkers[marker]) {
                midpointMarkers[marker].setLngLat(segmentMidpoint(part, index));
            }
            marker += 1;
        });
    }

    function cancelScheduledVisualSync() {
        if (visualRafId != null) {
            cancelAnimationFrame(visualRafId);
            visualRafId = null;
        }
    }

    function scheduleMapVisualizationSync() {
        if (visualRafId != null) {
            return;
        }
        visualRafId = requestAnimationFrame(function() {
            visualRafId = null;
            pushMapVisualizationOnly();
        });
    }

    function getStateSnapshot() {
        if (!workingParts || roadId == null) {
            return null;
        }
        return { roadId: roadId, geometry: workingGeometry() };
    }

    function applyStateSnapshot(state) {
        if (!state || roadId == null || String(state.roadId) !== String(roadId)) {
            return;
        }
        workingParts = window.GeometryNormalize.lineParts(state.geometry);
        geometryEdited();
    }

    function recordGeometryEditCheckpoint() {
        if (window.mapEditUndo && typeof window.mapEditUndo.recordBeforeEdit === 'function') {
            window.mapEditUndo.recordBeforeEdit();
        }
    }

    /** The user changed the shape: hand it to the rest of the editor and redraw the points. */
    function geometryEdited() {
        cancelScheduledVisualSync();
        pushStateToGlobals();
        rebuildMarkers();
    }

    function pushStateToGlobals() {
        var geometry = workingGeometry();
        if (!geometry) {
            return;
        }

        if (window.approvedLineBeingEdited) {
            window.approvedLineBeingEdited = Object.assign({}, window.approvedLineBeingEdited, {
                geometry: geometry
            });
        }
        if (window.selectedRiyadhRoad) {
            window.selectedRiyadhRoad = Object.assign({}, window.selectedRiyadhRoad, {
                geometry: geometry
            });
        }

        var editScreen = document.getElementById('editFeatureScreen');
        if (editScreen) {
            editScreen.setAttribute('data-request-geometry', JSON.stringify(geometry));
        }

        pushMapVisualizationOnly();

        if (window.lineDrawingHandler && typeof window.lineDrawingHandler.updateFeatureTypeVisualization === 'function') {
            window.lineDrawingHandler.updateFeatureTypeVisualization();
        }

        paintNewLegendSwatch();
    }

    function removeAllMarkers() {
        vertexMarkers.forEach(function(m) {
            try {
                m.remove();
            } catch (e) {}
        });
        vertexMarkers = [];
        midpointMarkers.forEach(function(m) {
            try {
                m.remove();
            } catch (e) {}
        });
        midpointMarkers = [];
    }

    function removeEditHint() {
        if (hintElement && hintElement.parentNode) {
            hintElement.parentNode.removeChild(hintElement);
        }
        hintElement = null;
    }

    function removeOriginalGhostLayer(mapRef) {
        var m = mapRef || mapInstance;
        if (!m) {
            return;
        }
        try {
            if (m.getLayer(GHOST_LAYER_ID)) {
                m.removeLayer(GHOST_LAYER_ID);
            }
            if (m.getSource(GHOST_SOURCE_ID)) {
                m.removeSource(GHOST_SOURCE_ID);
            }
        } catch (e) {}
    }

    function ensureOriginalGhostLayer(mapRef, savedGeometry) {
        removeOriginalGhostLayer(mapRef);
        if (!mapRef || !savedGeometry) {
            return;
        }
        var beforeId = null;
        try {
            var mlsSel = window.MapLineSelection;
            var overlayOutlineId = mlsSel ? mlsSel.OVERLAY_OUTLINE_LAYER_ID : null;
            var overlayLineId = mlsSel ? mlsSel.OVERLAY_LINE_LAYER_ID : null;
            if (mapRef.getLayer(overlayOutlineId)) {
                beforeId = overlayOutlineId;
            } else if (mapRef.getLayer(overlayLineId)) {
                beforeId = overlayLineId;
            }
            mapRef.addSource(GHOST_SOURCE_ID, {
                type: 'geojson',
                data: {
                    type: 'Feature',
                    geometry: savedGeometry,
                    properties: { kind: 'original-snapshot' }
                }
            });
            var layerDef = {
                id: GHOST_LAYER_ID,
                type: 'line',
                source: GHOST_SOURCE_ID,
                layout: { 'line-cap': 'round', 'line-join': 'round' },
                paint: {
                    'line-color': '#94a3b8',
                    'line-width': 2,
                    'line-opacity': 0.42,
                    'line-dasharray': [2.2, 2.4]
                }
            };
            if (beforeId) {
                mapRef.addLayer(layerDef, beforeId);
            } else {
                mapRef.addLayer(layerDef);
            }
        } catch (e2) {}
    }

    function showEditHint() {
        removeEditHint();
        var container = document.getElementById('mapContainer');
        if (!container || !mapInstance) {
            return;
        }

        var expanded = readLegendExpandedDefault();

        hintElement = document.createElement('aside');
        hintElement.className =
            'road-geometry-edit-hint' + (expanded ? '' : ' road-geometry-edit-hint--collapsed');
        hintElement.setAttribute(
            'aria-label',
            uiT('reshape_guide_aria', 'Reshape guide')
        );

        var chevronSvg =
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
            '<path d="M6 9l6 6 6-6"/>' +
            '</svg>';
        var tipAdd = tipHtml('reshape_tip_add', 'Tap {plus} to add a point', {
            plus: '<span class="rge-tips__plus">+</span>'
        });
        var tipRemove = tipHtml(
            'reshape_tip_remove',
            '{shift} + click a point to remove',
            { shift: '<kbd>Shift</kbd>' }
        );

        hintElement.innerHTML =
            '<div class="rge-card">' +
            '<button type="button" class="rge-card__toggle" aria-expanded="' +
            (expanded ? 'true' : 'false') +
            '" aria-controls="road-geometry-edit-hint-body" title="' +
            escapeHtmlAttr(uiT('reshape_guide_toggle_title', 'Show or hide reshape tips')) +
            '">' +
            '<span class="rge-card__title">' +
            escapeHtmlText(uiT('tool_reshape_road', 'Reshape')) +
            '</span>' +
            '<span class="rge-card__chev" aria-hidden="true">' +
            chevronSvg +
            '</span>' +
            '</button>' +
            '<div id="road-geometry-edit-hint-body" class="rge-card__body">' +
            '<div class="rge-legend" role="list">' +
            '<div class="rge-legend__item" role="listitem">' +
            '<span class="rge-legend__sample"><span class="rge-legend__line rge-legend__line--before"></span></span>' +
            '<span class="rge-legend__label">' +
            escapeHtmlText(uiT('reshape_legend_before', 'Before')) +
            '</span>' +
            '</div>' +
            '<div class="rge-legend__item" role="listitem">' +
            '<span class="rge-legend__sample" id="road-geometry-new-legend-swatch"></span>' +
            '<span class="rge-legend__label">' +
            escapeHtmlText(uiT('reshape_legend_editing', 'Editing')) +
            '</span>' +
            '</div>' +
            '</div>' +
            '<ul class="rge-tips">' +
            '<li>' +
            escapeHtmlText(uiT('reshape_tip_drag', 'Drag points to move the road')) +
            '</li>' +
            '<li>' +
            tipAdd +
            '</li>' +
            '<li>' +
            tipRemove +
            '</li>' +
            '</ul>' +
            '</div>' +
            '</div>';

        container.appendChild(hintElement);

        paintNewLegendSwatch();

        var toggleBtn = hintElement.querySelector('.rge-card__toggle');
        if (toggleBtn) {
            toggleBtn.addEventListener('click', function() {
                var collapsed = hintElement.classList.toggle('road-geometry-edit-hint--collapsed');
                toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
                persistLegendExpanded(!collapsed);
            });
        }
    }

    function projectPointOnSegment(p, a, b) {
        var x = p[0];
        var y = p[1];
        var x1 = a[0];
        var y1 = a[1];
        var x2 = b[0];
        var y2 = b[1];
        var dx = x2 - x1;
        var dy = y2 - y1;
        if (dx === 0 && dy === 0) {
            return [x1, y1];
        }
        var t = ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy);
        t = Math.max(0, Math.min(1, t));
        return [x1 + t * dx, y1 + t * dy];
    }

    function segmentDistanceSq(p, a, b) {
        var proj = projectPointOnSegment(p, a, b);
        var dx = p[0] - proj[0];
        var dy = p[1] - proj[1];
        return dx * dx + dy * dy;
    }

    function insertNearestPoint(click) {
        var best = null;
        forEachSegment(function(part, index) {
            var distance = segmentDistanceSq(click, part[index], part[index + 1]);
            if (!best || distance < best.distance) {
                best = { part: part, index: index, distance: distance };
            }
        });
        best.part.splice(
            best.index + 1,
            0,
            projectPointOnSegment(click, best.part[best.index], best.part[best.index + 1])
        );
    }

    function createVertexHandleElement(part, index, number) {
        var el = document.createElement('div');
        el.className = 'road-vertex-handle';
        el.setAttribute('role', 'button');
        el.setAttribute(
            'aria-label',
            uiT(
                'reshape_point_aria',
                'Point {n}. Drag to move. Shift+click to remove.'
            ).replace('{n}', String(number))
        );

        var dot = document.createElement('span');
        dot.className = 'road-vertex-handle__dot';
        el.appendChild(dot);

        el.addEventListener('click', function(ev) {
            if (!ev.shiftKey) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            if (part.length <= 2) {
                if (window.notify && typeof window.notify.tryShow === 'function') {
                    window.notify.tryShow(
                        uiT('toast_need_two_points', 'Need at least two points'),
                        'warning'
                    );
                }
                return;
            }
            recordGeometryEditCheckpoint();
            part.splice(index, 1);
            geometryEdited();
        });
        return el;
    }

    function createMidpointElement(part, index) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'road-midpoint-handle';
        btn.title = uiT('reshape_add_point', 'Add point');
        btn.setAttribute(
            'aria-label',
            uiT('reshape_add_point_aria', 'Add a point on this segment')
        );

        var inner = document.createElement('span');
        inner.className = 'road-midpoint-handle__inner';
        inner.setAttribute('aria-hidden', 'true');
        inner.textContent = '+';
        btn.appendChild(inner);

        btn.addEventListener('click', function(ev) {
            ev.preventDefault();
            ev.stopPropagation();
            recordGeometryEditCheckpoint();
            part.splice(index + 1, 0, segmentMidpoint(part, index));
            geometryEdited();
        });
        return btn;
    }

    function markerBaseOptions() {
        return { pitchAlignment: 'map', rotationAlignment: 'map' };
    }

    function setMidpointHandlesFaded(faded) {
        midpointMarkers.forEach(function(mm) {
            try {
                var elMp = mm.getElement();
                if (!elMp) {
                    return;
                }
                elMp.classList.toggle('road-midpoint-handle--faded', !!faded);
            } catch (e) {}
        });
    }

    function setMapCursor(cursor) {
        if (!mapInstance || !mapInstance.getCanvas) {
            return;
        }
        try {
            mapInstance.getCanvas().style.cursor = cursor || '';
        } catch (e) {}
    }

    function rebuildMarkers() {
        removeAllMarkers();
        if (!mapInstance || !workingParts || typeof maplibregl === 'undefined') {
            return;
        }

        forEachSegment(function(part, index) {
            var options = Object.assign(
                { element: createMidpointElement(part, index), draggable: false },
                markerBaseOptions()
            );
            midpointMarkers.push(
                new maplibregl.Marker(options)
                    .setLngLat(segmentMidpoint(part, index))
                    .addTo(mapInstance)
            );
        });
        workingParts.forEach(function(part) {
            part.forEach(function(point, index) {
                addVertexMarker(part, index);
            });
        });
    }

    function addVertexMarker(part, index) {
        var el = createVertexHandleElement(part, index, vertexMarkers.length + 1);
        var marker = new maplibregl.Marker(
            Object.assign({ element: el, draggable: true }, markerBaseOptions())
        )
            .setLngLat(part[index])
            .addTo(mapInstance);

        function followMarker() {
            var position = marker.getLngLat();
            part[index] = [position.lng, position.lat];
        }

        marker.on('dragstart', function() {
            recordGeometryEditCheckpoint();
            el.classList.add('road-vertex-handle--dragging');
            setMapCursor('grabbing');
            cancelScheduledVisualSync();
            setMidpointHandlesFaded(true);
        });
        marker.on('drag', function() {
            followMarker();
            scheduleMapVisualizationSync();
        });
        marker.on('dragend', function() {
            setMapCursor('');
            followMarker();
            geometryEdited();
        });

        vertexMarkers.push(marker);
    }

    function stop() {
        var preserveMvtHide = !!window.__riyadhPostSaveOverlayActive;
        cancelScheduledVisualSync();
        removeEditHint();
        var mapRef = mapInstance;
        removeOriginalGhostLayer(mapRef);
        if (!preserveMvtHide) {
            try {
                window.__roadGeometryEditActiveId = null;
            } catch (e0) {}
        }
        if (
            !window.__riyadhRoadSuppressMapPaint &&
            typeof window.reapplyRiyadhRoadLayerPaintStates === 'function'
        ) {
            window.reapplyRiyadhRoadLayerPaintStates();
        }
        removeAllMarkers();
        workingParts = null;
        roadId = null;

        if (mapRef && dblClickHandler) {
            try {
                mapRef.off('dblclick', dblClickHandler);
            } catch (e) {}
            dblClickHandler = null;
        }

        if (mapRef && doubleClickZoomWasEnabled) {
            try {
                if (mapRef.doubleClickZoom && mapRef.doubleClickZoom.enable) {
                    mapRef.doubleClickZoom.enable();
                }
            } catch (e2) {}
        }
        doubleClickZoomWasEnabled = false;
        mapInstance = null;

        if (!preserveMvtHide && typeof window.syncRiyadhRoadMapOverlayFromContext === 'function') {
            window.syncRiyadhRoadMapOverlayFromContext();
        }
        if (typeof window.syncRiyadhGeometryEditToolbarButton === 'function') {
            window.syncRiyadhGeometryEditToolbarButton();
        }
    }

    function startFromRiyadhContext() {
        stop();

        if (typeof window.isMapEditModeActive === 'function' && !window.isMapEditModeActive()) {
            return;
        }

        var ctx = window.approvedLineBeingEdited || window.selectedRiyadhRoad;
        if (!ctx || !ctx.is_riyadh_road || !ctx.geometry) {
            return;
        }

        if (
            window.PendingRoadLocks &&
            typeof window.PendingRoadLocks.assertRoadEditable === 'function' &&
            typeof window.PendingRoadLocks.resolveContextRoadId === 'function'
        ) {
            var lockId = window.PendingRoadLocks.resolveContextRoadId(ctx);
            if (lockId != null && !window.PendingRoadLocks.assertRoadEditable(lockId)) {
                return;
            }
        }

        mapInstance = getMap();
        if (!mapInstance) {
            return;
        }

        var parts = window.GeometryNormalize.lineParts(ctx.geometry);
        if (!parts.length) {
            if (window.notify && typeof window.notify.tryShow === 'function') {
                window.notify.tryShow(
                    uiT('toast_bad_geometry', "Can't edit this geometry."),
                    'error'
                );
            }
            return;
        }
        workingParts = parts;
        roadId = ctx.riyadh_road_id != null ? ctx.riyadh_road_id : ctx.id;

        showEditHint();
        try {
            window.__roadGeometryEditActiveId = roadId;
        } catch (eR) {}
        pushMapVisualizationOnly();
        if (typeof window.reapplyRiyadhRoadLayerPaintStates === 'function') {
            window.reapplyRiyadhRoadLayerPaintStates();
        }
        ensureOriginalGhostLayer(mapInstance, ctx.saved_geometry);
        rebuildMarkers();

        if (mapInstance.doubleClickZoom) {
            try {
                if (mapInstance.doubleClickZoom.isEnabled && mapInstance.doubleClickZoom.isEnabled()) {
                    doubleClickZoomWasEnabled = true;
                    mapInstance.doubleClickZoom.disable();
                } else {
                    doubleClickZoomWasEnabled = false;
                }
            } catch (e3) {
                doubleClickZoomWasEnabled = false;
            }
        }

        dblClickHandler = function(e) {
            var target = e.originalEvent && e.originalEvent.target;
            if (target && target.closest && target.closest('.road-vertex-handle, .road-midpoint-handle')) {
                return;
            }
            recordGeometryEditCheckpoint();
            insertNearestPoint([e.lngLat.lng, e.lngLat.lat]);
            geometryEdited();
        };
        mapInstance.on('dblclick', dblClickHandler);

        if (typeof window.syncRiyadhGeometryEditToolbarButton === 'function') {
            window.syncRiyadhGeometryEditToolbarButton();
        }
    }

    window.roadGeometryEdit = {
        startFromRiyadhContext: startFromRiyadhContext,
        stop: stop,
        getStateSnapshot: getStateSnapshot,
        applyStateSnapshot: applyStateSnapshot
    };

    window.refreshRoadShapeLegendSwatch = paintNewLegendSwatch;

    if (!window.__roadShapeLegendCatalogListener) {
        window.__roadShapeLegendCatalogListener = true;
        window.addEventListener('symbology:catalogLoaded', function() {
            paintNewLegendSwatch();
        });
    }
})();
