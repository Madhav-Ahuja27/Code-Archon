package backend

import (
	"encoding/json"
	"net/http"
)

type CreateOrderRequest struct {
	SKU      string `json:"sku"`
	Quantity int    `json:"quantity"`
}

type Handler struct {
	service *Service
}

func (h *Handler) CreateOrder(w http.ResponseWriter, r *http.Request) {
	var input CreateOrderRequest
	if err := json.NewDecoder(r.Body).Decode(&input); err != nil {
		http.Error(w, "invalid request", http.StatusBadRequest)
		return
	}

	order, err := h.service.CreateOrder(input.SKU, input.Quantity)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}

	w.WriteHeader(http.StatusCreated)
	_ = json.NewEncoder(w).Encode(order)
}
