document.addEventListener('DOMContentLoaded', () => {
    // maxOptions defaults to 50, which would hide the rest of the list
    new TomSelect("#id_option", { maxOptions: null });
    new TomSelect("#id_students", { maxOptions: null, plugins: ["remove_button"] });

    // A preview no longer describes the form once any of it is changed
    document.getElementById("bulk-assign").addEventListener("change", () => document.getElementById("preview")?.remove());
});
