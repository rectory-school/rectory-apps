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
const icon = (name) => {
    const namespace = "http://www.w3.org/2000/svg";

    const svg = document.createElementNS(namespace, "svg");
    svg.classList.add("icon");
    svg.setAttribute("aria-hidden", "true");

    const use = document.createElementNS(namespace, "use");
    use.setAttribute("href", `#icon-${name}`);
    svg.appendChild(use);

    return svg;
}

// Each group is {label, options}; an entry without a label is a lone option
const buildSelect = (groups) => {
    const select = document.createElement("select");

    for (const group of groups) {
        const parent = group.label ? select.appendChild(document.createElement("optgroup")) : select;
        if (group.label) {
            parent.label = group.label;
        }

        for (const { value, text, selected = false, disabled = false } of group.options) {
            const option = new Option(text, value, selected, selected);
            option.disabled = disabled;
            parent.appendChild(option);
        }
    }

    return select;
}

document.addEventListener('DOMContentLoaded', () => {
    const optionsById = JSON.parse(document.getElementById('all-options').textContent);
    const assignURL = JSON.parse(document.getElementById('assign-url').textContent);
    const csrfValue = JSON.parse(document.getElementById('csrf-token').textContent);

    document.querySelectorAll(".slot-grid-item.editable").forEach((elem) => {
        let editing = false;
        let saving = false;
        let picker = null;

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

            picker?.destroy();
            picker = null;

            const getSpace = () => {
                const space = document.createElement("span");
                space.innerText = " "

                return space;
            }

            const elems = [icon("edit")];

            if (currentLocked) {
                elems.push(getSpace());
                elems.push(icon("lock"));
            }


            elems.push(getSpace());

            if (currentOptionId && currentOptionId != 0) {
                currentSelectionSpan.innerText = getCurrentText();
            } else {
                currentSelectionSpan.innerText = "No assignment";
            }

            elems.push(currentSelectionSpan);

            elem.classList.remove("editing", "saving");
            elem.replaceChildren(...elems);
        }

        elem.addEventListener('click', (evt) => {
            if (editing || saving) {
                return;
            }

            editing = true;

            const toOption = (item, locked) => ({
                value: locked ? `${item.id}-locked` : `${item.id}`,
                text: item.display,
                selected: item.id === currentOptionId && currentLocked === locked,
            });

            const groups = [{ options: [{ value: "0", text: "Unassigned" }] }];

            // Without this, "Unassigned" would appear to be the current selection
            // and picking it would do nothing
            if (currentUnavailable) {
                groups[0].options.push({
                    value: `${currentOptionId}`,
                    text: getCurrentText(),
                    selected: true,
                    disabled: true,
                });
            }

            for (const [label, options] of [["Preferred", preferredOptions], ["Other", remainingOptions]]) {
                groups.push({ label, options: options.map((item) => toOption(item, false)) });

                if (allowLocking) {
                    groups.push({ label: `${label} (locked)`, options: options.map((item) => toOption(item, true)) });
                }
            }

            const save = async (rawId) => {
                let locked = false;
                if (rawId.endsWith("-locked")) {
                    rawId = rawId.slice(0, -7)
                    locked = true;
                }

                const id = mustInt(rawId);

                picker.destroy();
                picker = null;
                select.remove();

                const postData = {
                    slot_id: slotId,
                    student_id: studentId,
                    option_id: id,
                    admin_lock: locked,
                }

                const spinner = icon("spinner");
                spinner.classList.add("spin");

                elem.append(spinner);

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
            };

            const select = buildSelect(groups);
            // The current contents stay, hidden, so that the cell keeps its size
            elem.classList.add("editing");
            elem.append(select);

            // Both callbacks wait for Tom Select to finish before it is destroyed
            picker = new TomSelect(select, {
                maxOptions: null,
                dropdownParent: "body",
                plugins: ["dropdown_input"],
                onChange: (value) => {
                    saving = true;
                    elem.classList.add("saving");
                    setTimeout(() => save(value));
                },
                onDropdownClose: () => setTimeout(() => {
                    if (!saving) {
                        reset();
                    }
                }),
            });
            picker.open();
        });
    });
});
