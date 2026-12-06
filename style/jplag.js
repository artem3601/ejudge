/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

"use strict";

var main_filter_button = document.getElementById("jplag-main-filter");
if (main_filter_button) main_filter_button.addEventListener("click", function () {
    main_filter_button.form.elements.filter_expr.value = main_filter_button.dataset.filter;
});
var short_programs_button = document.getElementById("jplag-short-programs");
if (short_programs_button) short_programs_button.addEventListener("click", function () {
    short_programs_button.form.elements.minimum_tokens.value = "5";
});

var review_container = document.getElementById("jplag-review");
if (review_container) {
    var review_form = review_container.querySelector("form");
    var first_run = review_form.elements.first_run;
    var second_run = review_form.elements.second_run;
    function update_review_options() {
        var first = first_run.selectedOptions[0];
        Array.from(second_run.options).forEach(function (option) {
            option.disabled = !!option.value && (!first || !first.value
                || option.dataset.group !== first.dataset.group
                || option.dataset.userId === first.dataset.userId);
        });
        if (second_run.selectedOptions[0] && second_run.selectedOptions[0].disabled) second_run.value = "";
    }
    first_run.addEventListener("change", update_review_options);
    update_review_options();
    document.querySelectorAll("button.jplag-edit-review").forEach(function (button) {
        button.hidden = false;
        button.addEventListener("click", function () {
            first_run.value = button.dataset.first;
            update_review_options();
            second_run.value = button.dataset.second;
            review_form.elements.reviewed.checked = true;
            review_form.elements.comment.value = button.dataset.comment;
            review_form.elements.comment.focus();
        });
    });
}

document.querySelectorAll("a.jplag-report").forEach(function (link) {
    var script_url = new URL(document.currentScript.src);
    var viewer_url = new URL("jplag/", script_url);
    viewer_url.searchParams.set("file", link.href);
    link.href = viewer_url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
});
