const mustInt = (val) => {
    if (val === "") {
        return null;
    }

    if (val === "null") {
        return null;
    }

    const out = Number.parseInt(val);
    if (Number.isNaN(out)) {
        throw new Error(`Could not parse '${val}' as int`);
    }

    return out;
}

const mustInts = (val) => {
    if (val === "") {
        return [];
    }
    const items = val.split(",")

    return items.map((item) => mustInt(item));
}
document.addEventListener('DOMContentLoaded', () => {
    const optionsById = JSON.parse(document.getElementById('all-options').textContent);
    const assignURL = JSON.parse(document.getElementById('assign-url').textContent);
    const csrfValue = JSON.parse(document.getElementById('csrf-token').textContent);

    document.querySelectorAll(".slot-grid-item.editable").forEach((elem) => {
        let editing = false;
        let saving = false;

        const data = elem.dataset;

        const slotId = mustInt(data.slotId);
        const studentId = mustInt(data.studentId);
        let currentOptionId = mustInt(data.currentItemId);
        let currentLocked = mustInt(data.locked) === 1;
        // The assigned option may have been made unavailable since it was assigned
        let currentUnavailable = mustInt(data.unavailable) === 1;
        const preferredOptionIds = mustInts(data.preferredOptions);
        const remainingOptionIds = mustInts(data.remainingOptions);
        const preferredOptions = preferredOptionIds.map((id) => optionsById[id]);
        const remainingOptions = remainingOptionIds.map((id) => optionsById[id]);
        const allowLocking = mustInt(data.allowLocking) === 1;

        const currentSelectionSpan = elem.getElementsByClassName("current-selection")[0];

        const getCurrentText = () => {
            const display = optionsById[currentOptionId].display;
            return currentUnavailable ? `${display} (unavailable)` : display;
        }

        const reset = () => {
            editing = false;
            saving = false;

            const getSpace = () => {
                const space = document.createElement("span");
                space.innerText = " "

                return space;
            }

            const getIcon = (...classes) => {
                const icon = document.createElement("i");
                for (const s of classes) {
                    icon.classList.add(s);
                }

                return icon;
            }

            const elems = [getIcon("fa-solid", "fa-edit")];

            if (currentLocked) {
                elems.push(getSpace());
                elems.push(getIcon("fa-solid", "fa-lock"));
            }


            elems.push(getSpace());

            if (currentOptionId && currentOptionId != 0) {
                currentSelectionSpan.innerText = getCurrentText();
            } else {
                currentSelectionSpan.innerText = "No assignment";
            }

            elems.push(currentSelectionSpan);

            elem.classList.remove("saving");
            elem.replaceChildren(...elems);
        }

        elem.addEventListener('click', (evt) => {
            if (editing || saving) {
                return;
            }

            editing = true;

            const selectOptions = [{
                "id": 0,
                "text": "Unassigned",
            }]

            // Without this, "Unassigned" would appear to be the current selection
            // and picking it would do nothing
            if (currentUnavailable) {
                selectOptions.push({
                    "id": `${currentOptionId}`,
                    "text": getCurrentText(),
                    "selected": true,
                    "disabled": true,
                });
            }

            selectOptions.push({
                "text": "Preferred",
                "children": preferredOptions.map((item) => ({ id: `${item.id}`, text: item.display, selected: (item.id === currentOptionId && !currentLocked) }))
            });

            if (allowLocking) {
                selectOptions.push({
                    "text": "Preferred (locked)",
                    "children": preferredOptions.map((item) => ({ id: `${item.id}-locked`, text: item.display, selected: (item.id === currentOptionId && currentLocked) }))
                });
            }

            selectOptions.push({
                "text": "Other",
                "children": remainingOptions.map((item) => ({ id: `${item.id}`, text: item.display, selected: item.id === currentOptionId }))
            });

            if (allowLocking) {
                selectOptions.push({
                    "text": "Other (locked)",
                    "children": remainingOptions.map((item) => ({ id: `${item.id}-locked`, text: item.display, selected: (item.id === currentOptionId && currentLocked) }))
                });
            }

            const placeholder = document.createElement('select');
            elem.replaceChildren(placeholder);
            $(placeholder).select2({
                data: selectOptions
            });
            $(placeholder).select2('open');
            $(placeholder).on('select2:close', () => reset());
            $(placeholder).on('select2:select', async (selectEvt) => {
                let rawId = selectEvt.params.data.id;
                let locked = false;
                if (rawId.endsWith("-locked")) {
                    rawId = rawId.slice(0, -7)
                    locked = true;
                }

                const id = mustInt(rawId);

                saving = true;
                elem.classList.add("saving");

                const postData = {
                    slot_id: slotId,
                    student_id: studentId,
                    option_id: id,
                    admin_lock: locked,
                }

                const spinner = document.createElement("i");
                spinner.classList.add("fa-solid", "fa-spinner", "fa-spin");

                elem.replaceChildren(spinner);

                const resp = await fetch(assignURL, {
                    method: 'POST',
                    mode: 'cors',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': csrfValue,
                    },
                    body: JSON.stringify(postData),
                });

                const respData = await resp.json()
                if (!respData.success) {
                    alert(`Something went wrong during save: ${respData.code}`);
                    console.log(respData);
                    reset();
                    return;
                }

                currentOptionId = id;
                currentLocked = locked;
                currentUnavailable = false;
                reset();
            });
        });
    });
});
