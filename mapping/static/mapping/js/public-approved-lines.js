(function () {
    'use strict';

    function redirectToLogin() {
        const next = encodeURIComponent(
            window.location.pathname + window.location.search + window.location.hash
        );
        window.location.href = `/login/?next=${next}`;
    }

    window.geotrakMapLoaded.then(function (map) {
        const layerId = 'riyadh-roads-public-layer';
        map.on('click', layerId, redirectToLogin);
        map.on('mouseenter', layerId, function () {
            map.getCanvas().style.cursor = 'pointer';
        });
        map.on('mouseleave', layerId, function () {
            map.getCanvas().style.cursor = '';
        });
    });
})();
