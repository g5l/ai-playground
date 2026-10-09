import { TypeSafeClient } from "@typesafe-ai/sdk";

const client = new TypeSafeClient();

const models = await client.models.list();
console.log("Available models:");
for (const m of models) {
  console.log(`  ${m.name} (released ${m.release_date}) - ${m.description}`);
}

const { answers, usage } = await client.systemOne({
  state: { document: "Hello, this is a connectivity check." },
  questions: {
    isGreeting: { type: "noul", instructions: "Is this message a greeting?" },
  },
});

console.log("\nFirst systemOne call:");
console.log("  isGreeting (P yes):", answers.isGreeting.noul.toFixed(2));
console.log("  usage:", usage);
