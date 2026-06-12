(function () {
    function appendMessage(thread, text, role, options = {}) {
        const message = document.createElement("div");
        message.className = `cityrise-ai-message cityrise-ai-message-${role}`;
        const paragraph = document.createElement("p");
        paragraph.textContent = text;
        message.appendChild(paragraph);

        if (options.sources && options.sources.length) {
            const meta = document.createElement("div");
            meta.className = "cityrise-ai-meta";
            meta.textContent = `Nguon: ${options.sources.join(", ")}`;
            message.appendChild(meta);
        }

        if (options.suggestions && options.suggestions.length) {
            const suggestions = document.createElement("div");
            suggestions.className = "cityrise-ai-suggestions";
            options.suggestions.slice(0, 4).forEach((suggestion) => {
                const button = document.createElement("button");
                button.type = "button";
                button.textContent = suggestion;
                button.dataset.question = suggestion;
                suggestions.appendChild(button);
            });
            message.appendChild(suggestions);
        }

        thread.appendChild(message);
        thread.scrollTop = thread.scrollHeight;
        return message;
    }

    function bindPromptButtons(root, submitQuestion) {
        root.addEventListener("click", (event) => {
            const button = event.target.closest("[data-question]");
            if (!button) {
                return;
            }
            submitQuestion(button.dataset.question || button.textContent || "");
        });
    }

    function initCityRiseAI() {
        const root = document.querySelector(".cityrise-ai");
        if (!root || root.dataset.aiBound === "1") {
            return;
        }
        root.dataset.aiBound = "1";

        const form = root.querySelector(".cityrise-ai-form");
        const thread = root.querySelector(".cityrise-ai-thread");
        const questionInput = form && form.querySelector("[name='question']");
        const submitButton = form && form.querySelector("[type='submit']");
        if (!form || !thread || !questionInput || !submitButton) {
            return;
        }

        async function submitQuestion(rawQuestion) {
            const question = (rawQuestion || questionInput.value || "").trim();
            if (!question || submitButton.disabled) {
                return;
            }

            appendMessage(thread, question, "user");
            questionInput.value = "";
            submitButton.disabled = true;
            submitButton.textContent = "Sending";
            const waiting = appendMessage(thread, "Dang xu ly...", "bot");
            const payload = {
                question,
                visitor_name: form.querySelector("[name='visitor_name']").value,
                visitor_phone: form.querySelector("[name='visitor_phone']").value,
                visitor_email: form.querySelector("[name='visitor_email']").value,
            };

            try {
                const response = await fetch("/cityrise_ai/ask", {
                    method: "POST",
                    headers: {"Content-Type": "application/json"},
                    body: JSON.stringify(payload),
                });
                const data = await response.json();
                waiting.querySelector("p").textContent = data.answer || "Minh chua the tra loi cau hoi nay.";
                if (data.sources && data.sources.length) {
                    const meta = document.createElement("div");
                    meta.className = "cityrise-ai-meta";
                    meta.textContent = `Nguon: ${data.sources.join(", ")}`;
                    waiting.appendChild(meta);
                }
                if (data.suggestions && data.suggestions.length) {
                    const suggestions = document.createElement("div");
                    suggestions.className = "cityrise-ai-suggestions";
                    data.suggestions.slice(0, 4).forEach((suggestion) => {
                        const button = document.createElement("button");
                        button.type = "button";
                        button.textContent = suggestion;
                        button.dataset.question = suggestion;
                        suggestions.appendChild(button);
                    });
                    waiting.appendChild(suggestions);
                }
            } catch (error) {
                waiting.querySelector("p").textContent = "Ket noi dang gap loi. Ban vui long thu lai sau.";
            } finally {
                submitButton.disabled = false;
                submitButton.textContent = "Send";
                thread.scrollTop = thread.scrollHeight;
            }
        }

        form.addEventListener("submit", (event) => {
            event.preventDefault();
            submitQuestion();
        });

        questionInput.addEventListener("keydown", (event) => {
            if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                submitQuestion();
            }
        });

        bindPromptButtons(root, submitQuestion);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initCityRiseAI);
    } else {
        initCityRiseAI();
    }
})();
