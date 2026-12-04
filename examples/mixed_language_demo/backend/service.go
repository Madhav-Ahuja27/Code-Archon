package backend

import "fmt"

type Service struct {
	repository *Repository
}

func (s *Service) CreateOrder(sku string, quantity int) (*Order, error) {
	if err := validateOrder(sku, quantity); err != nil {
		return nil, err
	}

	return s.repository.Save(sku, quantity)
}

func validateOrder(sku string, quantity int) error {
	if sku == "" {
		return fmt.Errorf("sku is required")
	}
	if quantity < 1 {
		return fmt.Errorf("quantity must be positive")
	}
	return nil
}
