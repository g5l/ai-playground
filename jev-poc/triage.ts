import { choice, TypeSafeClient } from "@typesafe-ai/sdk";

const client = new TypeSafeClient(); // defaultModel: jev-latest

const messages = [
  "I was charged twice for the same PIX transfer, please fix it today!",
  "How do I change my card's contactless limit in the app?",
  "Someone logged into my account from another state, I didn't do that.",
];

for (const text of messages) {
  const { answers, usage } = await client.systemOne({
    state: { document: text },
    questions: {
      category: choice("What is this message about?", {
        billing: "Charges, fees, transfers, refunds",
        card: "Card settings, limits, blocking",
        security: "Fraud, unauthorized access, account takeover",
        other: null,
      }),
      needsHuman: {
        type: "noul",
        instructions: "Does this need a human agent rather than a help article?",
      },
      urgency: {
        type: "score",
        instructions: "How urgent is this?",
        criteria: ["Informational", "Can wait a day", "Same day", "Immediate risk to funds"],
      },
    },
  });

  console.log(text);
  console.log("  category:", answers.category.choice, answers.category.probabilities);
  console.log("  needs human (P yes):", answers.needsHuman.noul.toFixed(2));
  console.log("  urgency:", answers.urgency.score.toFixed(2));
  console.log("  tokens:", usage);
}
