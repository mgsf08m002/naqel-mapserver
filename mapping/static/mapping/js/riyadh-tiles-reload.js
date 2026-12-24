/**
 * Keeps the road tiles current: after this user's own changes, and by checking the shared
 * map version for changes made by others. Also loaded by the public landing map.
 */
(function () {
    'use strict';

    var MAP_SYNC_URL = '/mapping/api/riyadh-roads-map-sync/';
    var MAP_SYNC_INTERVAL_MS = 20000;
    var TILE_RELOAD_COALESCE_MS = 60;
    var TILE_RELOAD_AFTER_OVERLAY_MS = 120;

    var tileReloadTimer = null;
    var pendingVersion = null;
    /** Map version that the tiles on screen include. Null until the first check. */
    var loadedVersion = null;

    window.__riyadhTilesVersion = window.__riyadhTilesVersion || String(Date.now());
    window.__riyadhRoadsTileReloaders = window.__riyadhRoadsTileReloaders || [];

    function resolveVersion(version) {
        var text = version == null ? '' : String(version).trim();
        return text || window.__riyadhTilesVersion;
    }

    window.getRiyadhTilesVersionOrDefault = resolveVersion;

    window.buildRiyadhRoadsTileUrl = function (baseUrl, version) {
        if (!baseUrl) {
            return baseUrl;
        }
        var sep = baseUrl.indexOf('?') >= 0 ? '&' : '?';
        return baseUrl + sep + 'v=' + encodeURIComponent(resolveVersion(version));
    };

    window.registerRiyadhRoadsTileReloader = function (fn) {
        if (typeof fn === 'function') {
            window.__riyadhRoadsTileReloaders.push(fn);
        }
    };

    function reloadTiles() {
        tileReloadTimer = null;
        loadedVersion = pendingVersion;
        window.__riyadhTilesVersion = pendingVersion;
        window.__riyadhRoadsTileReloaders.forEach(function (fn) {
            try {
                fn(pendingVersion);
            } catch (e) {}
        });
    }

    function scheduleTilesReload(version, delay) {
        pendingVersion = String(version);
        clearTimeout(tileReloadTimer);
        tileReloadTimer = setTimeout(reloadTiles, delay);
    }

    /** Reload the roads when anyone changed them since the tiles on screen were loaded. */
    function checkMapVersion() {
        if (document.hidden || tileReloadTimer) {
            return;
        }
        fetch(MAP_SYNC_URL, { cache: 'no-store' })
            .then(function (response) {
                return response.ok ? response.json() : null;
            })
            .then(function (data) {
                if (!data || data.tiles_version == null || tileReloadTimer) {
                    return;
                }
                var version = String(data.tiles_version);
                if (loadedVersion == null) {
                    loadedVersion = version;
                } else if (version !== loadedVersion) {
                    scheduleTilesReload(version, TILE_RELOAD_COALESCE_MS);
                    // The public map has no road panel.
                    if (window.refreshOpenRiyadhRoad) {
                        return window.refreshOpenRiyadhRoad();
                    }
                }
            })
            .catch(function () {});
    }

    /** Show a new shape as an overlay until the fresh tiles are painted. */
    function beginPostSaveOverlay(roadId, featureLabel, geometry) {
        window.__riyadhPostSaveOverlayActive = true;
        window.__roadGeometryEditActiveId = roadId;
        if (typeof window.setSelectedOverlayGeometry === 'function') {
            window.setSelectedOverlayGeometry(geometry);
        }
        if (window.lineDrawingHandler) {
            window.lineDrawingHandler.updateRiyadhRoadVisualization(
                roadId,
                featureLabel || '',
                geometry
            );
        }
    }

    window.endRiyadhPostSaveOverlayBridge = function () {
        if (!window.__riyadhPostSaveOverlayActive) {
            return;
        }
        window.__riyadhPostSaveOverlayActive = false;
        window.__roadGeometryEditActiveId = null;
        if (typeof window.hideSelectedOverlayPaint === 'function') {
            window.hideSelectedOverlayPaint();
        }
        if (typeof window.setSelectedOverlayGeometry === 'function') {
            window.setSelectedOverlayGeometry(null);
        }
    };

    /** Soft MVT refresh via setTiles(?v=). Returns false if source/setTiles unavailable. */
    window.reloadMaplibreVectorTileSource = function (map, sourceId, baseTileUrl, version) {
        if (!map || !sourceId || !baseTileUrl) {
            return false;
        }
        var src = map.getSource(sourceId);
        if (!src || typeof src.setTiles !== 'function') {
            return false;
        }
        try {
            src.setTiles([window.buildRiyadhRoadsTileUrl(baseTileUrl, version)]);
            return true;
        } catch (eSet) {
            return false;
        }
    };

    /**
     * Show a saved, approved or deleted road on the map at once, then reload the tiles.
     * @param {object} data - The server's response.
     * @param {object} [editData] - What this user just saved; its shape bridges the tile reload.
     */
    window.applyRiyadhNetworkMutationResponse = function (data, editData) {
        var roadId = data.remote_road_id;
        if (roadId == null && editData) {
            roadId = editData.riyadh_road_id;
        }

        if (roadId != null && data.geometry_changed && editData && editData.geometry) {
            beginPostSaveOverlay(roadId, editData.current_feature_label, editData.geometry);
        }
        if (roadId != null && data.fclass && window.applyRiyadhRoadDbFclassFromDatabase) {
            window.applyRiyadhRoadDbFclassFromDatabase(roadId, data.fclass);
        }
        if (roadId != null && data.closure_applied && window.applyRiyadhRoadDbClosureFromDatabase) {
            window.applyRiyadhRoadDbClosureFromDatabase(roadId, data.road_closure);
        }
        if (data.tiles_version != null) {
            scheduleTilesReload(
                data.tiles_version,
                window.__riyadhPostSaveOverlayActive
                    ? TILE_RELOAD_AFTER_OVERLAY_MS
                    : TILE_RELOAD_COALESCE_MS
            );
        }
    };

    /** Batch map paint during save so side effects do not repaint separately. */
    window.runRiyadhRoadSaveMapTransition = function (fn) {
        window.__riyadhRoadSuppressMapPaint = true;
        try {
            fn();
        } finally {
            window.__riyadhRoadSuppressMapPaint = false;
            requestAnimationFrame(function () {
                if (typeof window.reapplyRiyadhRoadLayerPaintStates === 'function') {
                    window.reapplyRiyadhRoadLayerPaintStates();
                }
            });
        }
    };

    checkMapVersion();
    setInterval(checkMapVersion, MAP_SYNC_INTERVAL_MS);
    document.addEventListener('visibilitychange', checkMapVersion);
    window.addEventListener('focus', checkMapVersion);
})();
