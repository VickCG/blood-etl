"use strict";

function selectContents(node) {
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
}

async function copyCode(button) {
    const code = document.getElementById(button.dataset.copy);
    const status = button.closest(".snippet").querySelector(".copy-status");
    status.textContent = "";
    try {
        await navigator.clipboard.writeText(code.textContent);
        status.textContent = "Copied.";
    } catch {
        selectContents(code);
        status.textContent = "Copy failed. The text is selected: press Ctrl+C or Command+C.";
    }
}

function setUpTabs(container) {
    const list = container.querySelector('[role="tablist"]');
    const tabs = Array.from(list.querySelectorAll('[role="tab"]'));
    const panels = tabs.map((tab) => document.getElementById(tab.getAttribute("aria-controls")));

    function select(index) {
        tabs.forEach((tab, position) => {
            tab.setAttribute("aria-selected", String(position === index));
            tab.tabIndex = position === index ? 0 : -1;
            panels[position].hidden = position !== index;
        });
    }

    function handleKey(event, index) {
        const targets = {
            ArrowRight: (index + 1) % tabs.length,
            ArrowLeft: (index + tabs.length - 1) % tabs.length,
            Home: 0,
            End: tabs.length - 1,
        };
        if (!(event.key in targets)) {
            return;
        }
        event.preventDefault();
        select(targets[event.key]);
        tabs[targets[event.key]].focus();
    }

    tabs.forEach((tab, index) => {
        tab.addEventListener("click", () => select(index));
        tab.addEventListener("keydown", (event) => handleKey(event, index));
        panels[index].setAttribute("role", "tabpanel");
        panels[index].setAttribute("aria-labelledby", tab.id);
    });
    select(0);
    list.hidden = false;
}

function setUpCopy(button) {
    button.addEventListener("click", () => copyCode(button));
    button.hidden = false;
}

function setUpMenu(menu) {
    menu.addEventListener("click", (event) => {
        if (event.target.closest("a")) {
            menu.open = false;
        }
    });
    menu.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && menu.open) {
            menu.open = false;
            menu.querySelector("summary").focus();
        }
    });
}

document.querySelectorAll("[data-tabs]").forEach(setUpTabs);
document.querySelectorAll("[data-copy]").forEach(setUpCopy);
document.querySelectorAll(".menu").forEach(setUpMenu);
