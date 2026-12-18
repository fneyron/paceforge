(function () {
    'use strict';
    var form = document.getElementById('nouveau-test');
    if (!form) return;
    document.querySelectorAll('[data-open-test]').forEach(function (el) { el.addEventListener('click', function () { form.open = true; }); });
    if (location.hash === '#nouveau-test') form.open = true;
})();
