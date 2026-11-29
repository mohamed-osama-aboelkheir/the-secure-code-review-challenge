(function () {
  'use strict';

  document.querySelectorAll('[data-rs-theme-toggle]').forEach(function (button) {
    button.addEventListener('click', function () {
      var root = document.documentElement;
      var next = root.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-bs-theme', next);
      try { localStorage.setItem('rs-theme', next); } catch (e) { /* ignore */ }
    });
  });

  document.querySelectorAll('form[data-confirm]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (!window.confirm(form.getAttribute('data-confirm'))) event.preventDefault();
    });
  });

  document.querySelectorAll('[data-rs-autosubmit]').forEach(function (field) {
    field.addEventListener('change', function () { field.form.submit(); });
  });

  document.querySelectorAll('textarea[data-rs-tab-indent]').forEach(function (area) {
    area.addEventListener('keydown', function (event) {
      if (event.key !== 'Tab' || event.shiftKey) return;
      event.preventDefault();
      var start = area.selectionStart;
      area.setRangeText('    ', start, area.selectionEnd, 'end');
    });
  });

  var editor = document.querySelector('.rs-editor');
  if (editor) {
    var box = editor.querySelector('.rs-newbranch');
    var sync = function () {
      var choice = editor.querySelector('input[name="commit_choice"]:checked');
      box.classList.toggle('d-none', !choice || choice.value !== 'new-branch');
    };
    editor.querySelectorAll('input[name="commit_choice"]').forEach(function (r) { r.addEventListener('change', sync); });
    sync();
  }
})();
