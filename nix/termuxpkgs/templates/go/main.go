package main

import (
	"fmt"

	"github.com/google/uuid"
)

func main() {
	id := uuid.New().String()
	if len(id) != 36 {
		panic("uuid inesperado: " + id)
	}
	fmt.Println("termuxpkgs-go-ok uuid=" + id)
}
