document.addEventListener('DOMContentLoaded', () => {
    $("#id_option, #id_students").select2({ width: "100%" });

    // A preview no longer describes the form once any of it is changed
    $("#bulk-assign").on("change", () => $("#preview").remove());
});
