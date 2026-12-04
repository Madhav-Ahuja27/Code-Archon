package backend

import "time"

type Order struct {
	ID        string    `json:"id"`
	SKU       string    `json:"sku"`
	Quantity  int       `json:"quantity"`
	CreatedAt time.Time `json:"created_at"`
}

type Repository struct{}

func (r *Repository) Save(sku string, quantity int) (*Order, error) {
	return &Order{
		ID:        "demo-order-001",
		SKU:       sku,
		Quantity:  quantity,
		CreatedAt: time.Now(),
	}, nil
}
