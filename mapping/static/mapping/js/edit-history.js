/** My Edits and Review History: filters and a list that loads one page at a time. */
(function () {
    'use strict';

    var root = document.querySelector('.eh-page');
    if (!root) return;

    /** "my-edits" or "review-history": the page's element ids start with it. */
    var page = root.id.replace('-root', '');
    var isReviewHistory = page === 'review-history';
    var textPrefix = isReviewHistory ? 'rh_' : 'me_';

    var apiUrl = root.getAttribute('data-api-url');
    var mapBaseUrl = root.getAttribute('data-map-url');

    function byId(name) {
        return document.getElementById(page + '-' + name);
    }

    var loadingEl = byId('loading');
    var emptyEl = byId('empty');
    var listEl = byId('list');
    var tableBodyEl = byId('table-body');
    var countEl = byId('count');
    var countValueEl = byId('count-value');
    var loadMoreBtn = byId('load-more');
    var scopeRoot = byId('scope');
    var statusRoot = byId('status-filters');
    var categoryRoot = byId('category-filters');
    var startDateEl = byId('start-date');
    var endDateEl = byId('end-date');
    var clearBtn = byId('clear-filters');

    var activeStatus = '';
    var activeCategories = [];
    var activeScope = 'all';
    /** Edits on the page by id, so an edit that moved between pages is shown once. */
    var shownIds = {};
    var nextOffset = 0;
    var latestRequest = 0;

    var CAT_FALLBACKS = {
        layer_upload: 'Layer Upload',
        delete_road: 'Delete Road',
        new_road: 'New Road',
        add_road_label: 'Add Road Label',
        change_road_label: 'Change Road Label',
        new_road_geometry: 'New Road Geometry',
        new_feature_type: 'New Feature Type',
        road_attribute_edit: 'Road Attribute Edit'
    };

    function uiT(key, fallback) {
        if (typeof window.uiT === 'function') {
            return window.uiT(key, fallback);
        }
        return fallback != null ? fallback : key;
    }

    function pageText(key, fallback) {
        return uiT(textPrefix + key, fallback);
    }

    function escapeHtml(s) {
        if (s == null) return '';
        return String(s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function formatDate(iso) {
        if (typeof window.formatRiyadhDateTime === 'function') {
            return window.formatRiyadhDateTime(iso, '-');
        }
        return iso || '-';
    }

    /** The other person in the edit: who sent it, or who reviewed it. */
    function personLabel(item) {
        var person = isReviewHistory ? item.requester : item.reviewer;
        return (person && (person.name || person.username)) || '-';
    }

    function categoryLabel(item) {
        var key = String(item.request_category || '').trim();
        var fallback =
            item.request_category_label ||
            CAT_FALLBACKS[key] ||
            pageText('edit_fallback', 'Edit');
        if (!key) {
            return fallback;
        }
        return uiT('approval_cat_' + key, fallback);
    }

    function statusLabel(status) {
        if (status === 'pending') {
            return pageText('status_pending', 'Pending');
        }
        if (status === 'rejected') {
            return pageText('status_rejected', 'Rejected');
        }
        if (status === 'approved') {
            return pageText('status_approved', 'Approved');
        }
        return status;
    }

    function rejectionReasonText(item) {
        if (item.status !== 'rejected') {
            return '';
        }
        if (item.no_reason || !String(item.rejection_reason || '').trim()) {
            return uiT('reject_no_reason', 'No reason');
        }
        return String(item.rejection_reason).trim();
    }

    function startDateValue() {
        return startDateEl ? startDateEl.value : '';
    }

    function endDateValue() {
        return endDateEl ? endDateEl.value : '';
    }

    function buildApiUrl() {
        var params = new URLSearchParams();
        if (activeStatus) params.set('status', activeStatus);
        var start = startDateValue();
        var end = endDateValue();
        if (start) params.set('start_date', start);
        if (end) params.set('end_date', end);
        activeCategories.forEach(function (category) {
            params.append('category', category);
        });
        if (isReviewHistory) params.set('scope', activeScope);
        params.set('offset', String(nextOffset));
        return apiUrl + '?' + params.toString();
    }

    function hasActiveFilters() {
        return !!(
            activeScope !== 'all' ||
            activeStatus ||
            startDateValue() ||
            endDateValue() ||
            activeCategories.length
        );
    }

    function syncClearButton() {
        if (clearBtn) clearBtn.hidden = !hasActiveFilters();
    }

    function updateCount(count) {
        if (!countEl || !countValueEl) return;
        countValueEl.textContent = pageText('count', '{n} edits').replace(
            '{n}',
            String(count)
        );
        countEl.hidden = false;
    }

    function setActiveChip(container, btn) {
        container.querySelectorAll('.eh-chip').forEach(function (chip) {
            chip.classList.toggle('is-active', chip === btn);
        });
    }

    function syncCategoryChips() {
        if (!categoryRoot) return;
        var showAll = activeCategories.length === 0;
        categoryRoot.querySelectorAll('[data-category]').forEach(function (chip) {
            if (chip.hasAttribute('data-category-all')) {
                chip.classList.toggle('is-active', showAll);
                return;
            }
            var value = chip.getAttribute('data-category') || '';
            chip.classList.toggle('is-active', !showAll && activeCategories.indexOf(value) >= 0);
        });
    }

    function setViewState(state) {
        if (loadingEl) loadingEl.hidden = state !== 'loading';
        if (emptyEl) emptyEl.hidden = state !== 'empty';
        if (listEl) listEl.hidden = state !== 'list';
    }

    function clearAllFilters() {
        activeStatus = '';
        activeCategories = [];

        setActiveChip(statusRoot, statusRoot.querySelector('[data-status=""]'));
        if (scopeRoot) {
            activeScope = 'all';
            setActiveChip(scopeRoot, scopeRoot.querySelector('[data-scope="all"]'));
        }
        if (startDateEl) startDateEl.value = '';
        if (endDateEl) endDateEl.value = '';
        syncCategoryChips();
        syncClearButton();
        fetchItems();
    }

    function buildRow(item) {
        var clickable = item.can_open_on_map && item.map_road_id != null;
        var title =
            String(item.road_name || '').trim() ||
            uiT('unnamed_road', 'Unnamed Road');
        var status = item.status || 'pending';
        var featureType = String(item.current_feature_label || '').trim();
        if (featureType && typeof window.displayFeatureTypeLabel === 'function') {
            featureType = window.displayFeatureTypeLabel(featureType);
        }
        var subtitle = item.shapefile_name
            ? pageText('layer_prefix', 'Layer: {name}').replace(
                  '{name}',
                  String(item.shapefile_name)
              )
            : featureType;
        var reason = rejectionReasonText(item);

        var row = document.createElement('div');
        row.className = 'eh-row' + (clickable ? ' is-clickable' : '');
        row.setAttribute('role', clickable ? 'button' : 'row');
        if (clickable) {
            row.setAttribute('tabindex', '0');
            row.setAttribute(
                'aria-label',
                pageText('open_road_aria', 'Open approved road on map: {name}').replace(
                    '{name}',
                    title
                )
            );
        }

        row.innerHTML =
            '<div class="eh-row__road-cell">' +
            '<span class="eh-row__road">' +
            escapeHtml(title) +
            '</span>' +
            (subtitle && subtitle !== title
                ? '<span class="eh-row__sub">' + escapeHtml(subtitle) + '</span>'
                : '') +
            '</div>' +
            '<span class="eh-row__type">' +
            escapeHtml(categoryLabel(item)) +
            '</span>' +
            '<div class="eh-row__status-cell">' +
            '<span class="eh-row__status eh-row__status--' +
            escapeHtml(status) +
            '">' +
            escapeHtml(statusLabel(status)) +
            '</span>' +
            (reason
                ? '<span class="eh-row__reason" dir="auto" title="' +
                  escapeHtml(reason) +
                  '">' +
                  escapeHtml(reason) +
                  '</span>'
                : '') +
            '</div>' +
            '<span class="eh-row__date">' +
            formatDate(item.created_at) +
            '</span>' +
            '<span class="eh-row__person">' +
            escapeHtml(personLabel(item)) +
            '</span>';

        if (clickable) {
            function goToMap() {
                var sep = mapBaseUrl.indexOf('?') >= 0 ? '&' : '?';
                window.location.href =
                    mapBaseUrl +
                    sep +
                    'road=' +
                    encodeURIComponent(String(item.map_road_id));
            }
            row.addEventListener('click', goToMap);
            row.addEventListener('keydown', function (e) {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    goToMap();
                }
            });
        }

        return row;
    }

    function showEmpty(message) {
        setViewState('empty');
        emptyEl.querySelector('p').textContent = message;
        updateCount(0);
    }

    function showPage(data) {
        data.requests.forEach(function (item) {
            if (!shownIds[item.id]) {
                shownIds[item.id] = true;
                tableBodyEl.appendChild(buildRow(item));
            }
        });
        nextOffset += data.requests.length;
        loadMoreBtn.hidden = !data.has_more;
        setViewState('list');
        updateCount(data.total);
    }

    function loadPage() {
        var request = ++latestRequest;
        var firstPage = nextOffset === 0;
        loadMoreBtn.disabled = true;
        window.apiFetch(buildApiUrl())
            .then(function (res) {
                return res.json();
            })
            .then(function (data) {
                if (request !== latestRequest) return;
                if (!data.success) {
                    throw new Error('load_failed');
                }
                if (data.total === 0) {
                    showEmpty(pageText('empty', 'No edits match these filters.'));
                    return;
                }
                showPage(data);
            })
            .catch(function () {
                if (request !== latestRequest) return;
                var message = uiT('toast_couldnt_load', "Couldn't load");
                if (firstPage) {
                    showEmpty(message);
                    countEl.hidden = true;
                }
                window.notify.tryShow(message, 'error');
            })
            .finally(function () {
                if (request === latestRequest) loadMoreBtn.disabled = false;
            });
    }

    /** Start over from the first page, after opening the page or changing a filter. */
    function fetchItems() {
        nextOffset = 0;
        shownIds = {};
        tableBodyEl.innerHTML = '';
        setViewState('loading');
        loadPage();
    }

    loadMoreBtn.addEventListener('click', loadPage);

    if (scopeRoot) {
        scopeRoot.addEventListener('click', function (e) {
            var btn = e.target.closest('[data-scope]');
            if (!btn) return;
            activeScope = btn.getAttribute('data-scope');
            setActiveChip(scopeRoot, btn);
            syncClearButton();
            fetchItems();
        });
    }

    if (statusRoot) {
        statusRoot.addEventListener('click', function (e) {
            var btn = e.target.closest('[data-status]');
            if (!btn) return;
            activeStatus = btn.getAttribute('data-status') || '';
            setActiveChip(statusRoot, btn);
            syncClearButton();
            fetchItems();
        });
    }

    if (categoryRoot) {
        categoryRoot.addEventListener('click', function (e) {
            var btn = e.target.closest('[data-category]');
            if (!btn) return;

            if (btn.hasAttribute('data-category-all')) {
                activeCategories = [];
            } else {
                var value = btn.getAttribute('data-category') || '';
                if (!value) return;
                var index = activeCategories.indexOf(value);
                if (index >= 0) {
                    activeCategories.splice(index, 1);
                } else {
                    activeCategories.push(value);
                }
            }

            syncCategoryChips();
            syncClearButton();
            fetchItems();
        });
    }

    if (startDateEl) {
        startDateEl.addEventListener('change', function () {
            syncClearButton();
            fetchItems();
        });
    }
    if (endDateEl) {
        endDateEl.addEventListener('change', function () {
            syncClearButton();
            fetchItems();
        });
    }
    if (clearBtn) clearBtn.addEventListener('click', clearAllFilters);

    syncCategoryChips();
    syncClearButton();
    fetchItems();
})();
