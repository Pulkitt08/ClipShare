document.querySelectorAll(".reaction-form").forEach((form) => {
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const card = form.closest("article");
        const status = card.querySelector(".reaction-status");
        const forms = card.querySelectorAll(".reaction-form");
        const buttons = card.querySelectorAll(".reaction-form button");
        status.textContent = "";
        buttons.forEach((button) => { button.disabled = true; });

        try {
            const response = await fetch(form.action, {
                method: "POST",
                body: new FormData(form),
                headers: { Accept: "application/json" },
            });
            if (!response.ok) {
                throw new Error("Reaction request failed.");
            }
            const { counts, selected } = await response.json();
            forms.forEach((reactionForm) => {
                const reaction = reactionForm.elements.namedItem("reaction").value;
                const button = reactionForm.querySelector("button");
                button.querySelector("span").textContent = counts[reaction] ?? 0;
                button.setAttribute("aria-pressed", String(reaction === selected));
                reactionForm.elements.namedItem("remove").value = reaction === selected ? "1" : "0";
            });
        } catch {
            status.textContent = "Could not save your reaction. Try again.";
        } finally {
            buttons.forEach((button) => { button.disabled = false; });
        }
    });
});

document.querySelectorAll(".delete-form").forEach((form) => {
    form.addEventListener("submit", (event) => {
        if (!window.confirm("Delete this post?")) {
            event.preventDefault();
        }
    });
});
