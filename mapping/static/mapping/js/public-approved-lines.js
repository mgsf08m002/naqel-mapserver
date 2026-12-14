(function () {
    'use strict';

    function redirectToLogin() {
        const next = encodeURIComponent(
            window.location.pathname + window.location.search + window.location.hash
        );
        window.location.href = `/login/?next=${next}`;
    }

    function attachPublicTileRoadRedirect() {
        if (typeof map === 'undefined' || !map) return;
        if (!map.getLayer('riyadh-roads-public-layer')) return;

        try {
            map.on('click', 'riyadh-roads-public-layer', function () {
                redirectToLogin();
            });
            map.on('mouseenter', 'riyadh-roads-public-layer', function () {
                map.getCanvas().style.cursor = 'pointer';
            });
            map.on('mouseleave', 'riyadh-roads-public-layer', function () {
                map.getCanvas().style.cursor = '';
            });
        } catch (e) {}
    }

    function init() {
        if (typeof map === 'undefined' || !map) {
            setTimeout(init, 100);
            return;
        }
        map.on('load', function () {
            attachPublicTileRoadRedirect();
        });
        map.on('style.load', function () {
            attachPublicTileRoadRedirect();
        });
        if (map.loaded()) {
            attachPublicTileRoadRedirect();
        }
    }

    init();
})();

