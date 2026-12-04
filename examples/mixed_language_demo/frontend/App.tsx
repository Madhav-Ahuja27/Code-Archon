import { createOrder } from "../client/orders";

export function App() {
  async function handleSubmit() {
    return createOrder({ sku: "BOOK-001", quantity: 1 });
  }

  return <button onClick={handleSubmit}>Create order</button>;
}
