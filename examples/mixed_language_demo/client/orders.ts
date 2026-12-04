import { request } from "./http";

export type OrderInput = {
  sku: string;
  quantity: number;
};

export async function createOrder(input: OrderInput) {
  return request("/api/orders", {
    method: "POST",
    body: JSON.stringify(input),
  });
}
